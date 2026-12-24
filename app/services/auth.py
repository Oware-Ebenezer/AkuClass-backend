"""Sign-in, sessions and passwords (contract §6)."""

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core import security
from app.core.audit import Trail
from app.core.errors import ApiError, field_problem
from app.models import RefreshSession, SignInAttempt, User
from app.repositories import sessions, users

log = logging.getLogger("akuclass")

IDLE_LIFETIME = timedelta(hours=8)  # §6.10
SESSION_LIFETIME = timedelta(hours=24)
REPLACED_TOKEN_GRACE = timedelta(seconds=30)
ATTEMPT_WINDOW = timedelta(minutes=15)  # §6.3
FAILURES_PER_LOGIN = 5
FAILURES_PER_ADDRESS = 50  # a whole school often shares one address


@dataclass(frozen=True)
class SignedInTokens:
    access_token: str
    refresh_token: str
    refresh_seconds: int


def _issue(db: Session, user: User, session_id: UUID, session_ends: datetime, key: str) -> SignedInTokens:
    now = datetime.now(UTC)
    token = security.new_refresh_token()
    expires = min(now + IDLE_LIFETIME, session_ends)
    db.add(
        RefreshSession(
            user_id=user.id,
            session_id=session_id,
            token_hash=security.token_hash(token),
            expires_at=expires,
            session_expires_at=session_ends,
        )
    )
    access = security.make_access_token(user.id, session_id, key)
    return SignedInTokens(access, token, int((expires - now).total_seconds()))


def _count_attempt(db: Session, login_hash: str, address: str) -> None:
    """Counts the attempt as failed before the password is checked; a correct password removes it again."""
    sessions.lock_login(db, login_hash)
    now = datetime.now(UTC)
    since = now - ATTEMPT_WINDOW
    limits = (
        sessions.nth_latest_failure(db, SignInAttempt.login_hash, login_hash, since, FAILURES_PER_LOGIN),
        sessions.nth_latest_failure(db, SignInAttempt.ip_address, address, since, FAILURES_PER_ADDRESS),
    )
    if reached := [t for t in limits if t]:
        wait = max(1, math.ceil((max(reached) + ATTEMPT_WINDOW - now).total_seconds()))
        message = "Too many attempts. Try again later."
        raise ApiError(429, "TOO_MANY_ATTEMPTS", message, headers={"Retry-After": str(wait)})
    db.add(SignInAttempt(login_hash=login_hash, ip_address=address, created_at=now))
    db.commit()  # kept even if this request breaks, and frees the lock before the slow part


def sign_in(db: Session, login: str, password: str, address: str, key: str, trail: Trail) -> SignedInTokens:
    login = login.strip().lower()
    login_hash = security.keyed_hash(login, key)
    _count_attempt(db, login_hash, address)

    user = users.by_login(db, login)
    db.commit()  # checking the password takes a while; do not hold a connection meanwhile
    checked_hash = user.password_hash if user else None
    if user:
        trail.about(user)
    if not security.password_matches(password, checked_hash):
        message = "The login or password is incorrect."
        raise ApiError(401, "INVALID_CREDENTIALS", message, audit=user is not None)

    user = users.lock(db, user.id)
    if user is None or user.password_hash != checked_hash:  # changed while we were checking the old one
        raise ApiError(401, "INVALID_CREDENTIALS", "The login or password is incorrect.", audit=True)
    sessions.forget_failures(db, login_hash)
    if not user.may_sign_in:
        db.commit()
        raise ApiError(403, "ACCOUNT_INACTIVE", "This account is not active.")

    now = datetime.now(UTC)
    user.last_login_at = now
    trail.actor_user_id = user.id
    trail.success(db)
    return _issue(db, user, uuid4(), now + SESSION_LIFETIME, key)


def _session_expired() -> ApiError:
    return ApiError(401, "SESSION_EXPIRED", "Your session has ended. Please sign in again.")


def refresh(db: Session, token: str | None, key: str) -> SignedInTokens:
    row = sessions.by_token(db, security.token_hash(token)) if token else None
    if row is None:
        raise _session_expired()
    user = users.lock(db, row.user_id)
    row = sessions.by_token(db, row.token_hash)  # again, now that nothing else can change it
    now = datetime.now(UTC)
    if row is None or row.revoked_at or min(row.expires_at, row.session_expires_at) <= now or not user.may_sign_in:
        raise _session_expired()
    if row.replaced_at and now - row.replaced_at > REPLACED_TOKEN_GRACE:
        sessions.end(db, now, user_id=user.id, only=row.session_id)
        db.commit()
        log.warning("A replaced refresh token was used again. Session %s of user %s ended.", row.session_id, user.id)
        raise _session_expired()
    row.replaced_at = row.replaced_at or now
    return _issue(db, user, row.session_id, row.session_expires_at, key)


def sign_out(db: Session, token: str | None) -> None:
    row = sessions.by_token(db, security.token_hash(token)) if token else None
    if row:
        users.lock(db, row.user_id)
        sessions.end(db, datetime.now(UTC), user_id=row.user_id, only=row.session_id)


def change_password(db: Session, user: User, session_id: UUID, current: str, new: str, trail: Trail) -> None:
    trail.about(user)
    user = users.lock(db, user.id)
    if not security.password_matches(current, user.password_hash):
        raise field_problem("current_password", "INVALID", "The current password is incorrect.")
    if new == current:
        raise field_problem("new_password", "INVALID", "Choose a password different from the current one.")
    user.password_hash = security.hash_password(new)
    user.must_change_password = False
    sessions.end(db, datetime.now(UTC), user_id=user.id, keep=session_id)
    trail.success(db)


def issue_temporary_password(db: Session, user: User) -> str:
    """Contract §6.9. Ends all of the user's sessions. The caller shows the password once and never stores it."""
    user = users.lock(db, user.id)
    password = security.temporary_password()
    user.password_hash = security.hash_password(password)
    user.must_change_password = True
    sessions.end(db, datetime.now(UTC), user_id=user.id)
    return password

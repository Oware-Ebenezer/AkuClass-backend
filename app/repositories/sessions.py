from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import RefreshSession, SignInAttempt, User


def by_token(db: Session, token_hash: str) -> RefreshSession | None:
    query = select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    return db.scalar(query, execution_options={"populate_existing": True})


def is_live(db: Session, user_id: UUID, session_id: UUID, now: datetime) -> bool:
    live = select(RefreshSession.id).where(
        RefreshSession.session_id == session_id,
        RefreshSession.user_id == user_id,
        RefreshSession.revoked_at.is_(None),
        RefreshSession.session_expires_at > now,
    )
    return db.scalar(live.limit(1)) is not None


def end(db: Session, now: datetime, *, user_id: UUID, only: UUID | None = None, keep: UUID | None = None) -> None:
    """Ends the user's sessions: all of them, `only` one, or all but the one to `keep`."""
    query = update(RefreshSession).where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
    if only:
        query = query.where(RefreshSession.session_id == only)
    if keep:
        query = query.where(RefreshSession.session_id != keep)
    db.execute(query.values(revoked_at=now))


def end_all(db: Session, now: datetime, user_ids: Collection[UUID]) -> None:
    """Ends every session of these users. Expects them to be locked (see users.lock_all)."""
    query = update(RefreshSession).where(RefreshSession.user_id.in_(user_ids), RefreshSession.revoked_at.is_(None))
    db.execute(query.values(revoked_at=now), execution_options={"synchronize_session": False})


def end_school(db: Session, now: datetime, school_id: UUID) -> None:
    """Ends the sessions of everyone in the school. Locks the users first, always in the same order (see users.lock)."""
    members = select(User.id).where(User.school_id == school_id)
    db.execute(members.order_by(User.id).with_for_update(key_share=True)).all()
    query = update(RefreshSession).where(RefreshSession.user_id.in_(members), RefreshSession.revoked_at.is_(None))
    db.execute(query.values(revoked_at=now), execution_options={"synchronize_session": False})


def lock_login(db: Session, login_hash: str) -> None:
    """Attempts for one login name are counted one after another, so sending many at once does not get around it."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(login_hash, 1))))


def nth_latest_failure(db: Session, column, value: str, since: datetime, n: int) -> datetime | None:
    """When the n-th latest failure happened, or None if there are fewer."""
    query = select(SignInAttempt.created_at).where(column == value, SignInAttempt.created_at > since)
    return db.scalar(query.order_by(SignInAttempt.created_at.desc()).offset(n - 1).limit(1))


def forget_failures(db: Session, login_hash: str) -> None:
    db.execute(delete(SignInAttempt).where(SignInAttempt.login_hash == login_hash))

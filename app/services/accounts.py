"""Accounts that someone else manages: school admins, teachers and students (contract §6.9, §10.14).

Each function but `unique_email` and `lock` expects a user that is already locked.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, refuse_duplicate
from app.models import User, UserStatus
from app.repositories import sessions, users
from app.services.auth import issue_temporary_password


def unique_email(db: Session):
    message = "Someone on AkuClass already uses this email address."
    return refuse_duplicate(db, "uq_users_email", "email", message)


def lock(db: Session, user: User, entity_id: UUID, trail: Trail) -> User:
    """`entity_id` is what the audit log names: the student, the teacher, or the user of a school admin."""
    trail.school_id, trail.entity_id = user.school_id, entity_id
    return users.lock(db, user.id)


def first_password(db: Session, user: User, repeat: bool, trail: Trail) -> str:
    """§6.9: a repeated create request gets a new temporary password, as long as nobody has used the account."""
    if repeat:
        trail.action = trail.action.replace(".create", ".reset_password")
    if user.status != UserStatus.ACTIVE or not user.must_change_password:
        raise conflict("This person was already added. Reset their password if they need a new one.")
    if repeat:
        trail.success(db)
    return issue_temporary_password(db, user)


def set_status(db: Session, user: User, status: UserStatus, trail: Trail) -> None:
    user.status = status
    if status != UserStatus.ACTIVE:
        sessions.end(db, datetime.now(UTC), user_id=user.id)
    trail.success(db)


def reset_password(db: Session, user: User, trail: Trail) -> str:
    if user.status != UserStatus.ACTIVE:
        raise conflict("Make this account active before resetting its password.")
    password = issue_temporary_password(db, user)
    trail.success(db)
    return password

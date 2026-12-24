"""Accounts of school admins, managed by a Super Admin (contract §6.9, §10.19)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import field_problem
from app.core.permissions import not_found, school_divisions
from app.models import Role, School, Scope, User, UserStatus
from app.repositories import sessions, users
from app.schemas.schools import AdminCreate, AdminUpdate
from app.services import accounts, schools


def _need_fit(school: School, scope: Scope) -> None:
    divisions = school_divisions(school.school_type)
    if not (len(divisions) == 2 if scope == Scope.BOTH else scope.value in divisions):
        raise field_problem("administrative_scope", "INVALID", "This school does not have that division.")


def of_school(db: Session, school_id: UUID) -> list[User]:
    return users.admins_of(db, [schools.get(db, school_id).id])


def _lock(db: Session, user_id: UUID, trail: Trail) -> User:
    """Holds the school as well, so its divisions cannot change meanwhile."""
    user = db.get(User, user_id)
    if user is None or user.role != Role.SCHOOL_ADMIN:
        raise not_found("Admin was not found.")
    schools.lock(db, user.school_id, trail)
    return accounts.lock(db, user, user.id, trail)


def create(db: Session, school_id: UUID, values: AdminCreate, trail: Trail) -> User:
    """The account cannot be used until `issue_first_password` gives it a password."""
    school = schools.lock(db, school_id, trail)
    _need_fit(school, values.administrative_scope)
    user = User(role=Role.SCHOOL_ADMIN, school=school, password_hash="!", **values.model_dump())  # noqa: S106
    with accounts.unique_email(db):
        db.add(user)
    trail.about(user)
    trail.success(db)
    return user


def issue_first_password(db: Session, user_id: UUID, repeat: bool, trail: Trail) -> tuple[User, str]:
    user = _lock(db, user_id, trail)
    return user, accounts.first_password(db, user, repeat, trail)


def update(db: Session, user_id: UUID, values: AdminUpdate, trail: Trail) -> User:
    user = _lock(db, user_id, trail)
    changes = values.model_dump(exclude_unset=True)
    scope = changes.get("administrative_scope", user.administrative_scope)
    if scope != user.administrative_scope:
        _need_fit(user.school, scope)
        sessions.end(db, datetime.now(UTC), user_id=user.id)
    with accounts.unique_email(db):
        for name, value in changes.items():
            setattr(user, name, value)
    trail.success(db)
    return user


def set_status(db: Session, user_id: UUID, status: UserStatus, trail: Trail) -> User:
    user = _lock(db, user_id, trail)
    accounts.set_status(db, user, status, trail)
    return user


def reset_password(db: Session, user_id: UUID, trail: Trail) -> tuple[User, str]:
    user = _lock(db, user_id, trail)
    return user, accounts.reset_password(db, user, trail)

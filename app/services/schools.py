"""Schools (contract §8.1, §9.1, §10.18)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, refuse_duplicate
from app.core.permissions import not_found, school_divisions
from app.models import School, SchoolStatus, SchoolType, Scope
from app.repositories import classes, schools, sessions, users
from app.schemas.schools import SchoolCreate, SchoolUpdate


def _unique_code(db: Session):
    return refuse_duplicate(db, "uq_schools_code", "code", "Another school already uses this code.")


def get(db: Session, school_id: UUID) -> School:
    school = db.get(School, school_id)
    if school is None:
        raise not_found("School was not found.")
    return school


def lock(db: Session, school_id: UUID, trail: Trail) -> School:
    school = schools.lock(db, school_id)
    if school is None:
        raise not_found("School was not found.")
    trail.school_id = school.id
    return school


def create(db: Session, values: SchoolCreate, trail: Trail) -> School:
    school = School(**values.model_dump())
    with _unique_code(db):
        db.add(school)
    trail.school_id = trail.entity_id = school.id
    trail.success(db)
    return school


def update(db: Session, school_id: UUID, values: SchoolUpdate, trail: Trail) -> School:
    school = lock(db, school_id, trail)
    trail.entity_id = school.id
    changes = values.model_dump(exclude_unset=True)
    if changes.get("code", school.code) != school.code and schools.has_students(db, school.id):
        message = "The code cannot change once the school has students, because their usernames are built from it."
        raise conflict(message, "code")
    if "school_type" in changes:
        _check_removed_divisions(db, school, changes["school_type"])
    with _unique_code(db):
        for name, value in changes.items():
            setattr(school, name, value)
    trail.success(db)
    return school


def _check_removed_divisions(db: Session, school: School, new_type: SchoolType) -> None:
    removed = school_divisions(school.school_type) - school_divisions(new_type)
    scopes = {a.administrative_scope for a in users.admins_of(db, [school.id])} if removed else set()
    in_use = classes.active_divisions(db, school.id) if removed else set()
    for division in sorted(removed):
        if division in in_use:
            message = f"{division} cannot be removed while the school has active {division} classes."
            raise conflict(message, "school_type")
        if scopes & {Scope(division), Scope.BOTH}:
            message = f"{division} cannot be removed while an admin manages it. Change what that admin manages first."
            raise conflict(message, "school_type")


def set_status(db: Session, school_id: UUID, status: SchoolStatus, trail: Trail) -> School:
    school = lock(db, school_id, trail)
    trail.entity_id = school.id
    if school.status != status:
        school.status = status
        # Also when it opens again: a sign-in at the very moment of suspending could have left a session behind.
        sessions.end_school(db, datetime.now(UTC), school.id)
    trail.success(db)
    return school

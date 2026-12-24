"""Subjects (contract §7.5, §9.9, §10.5)."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, field_problem, refuse_duplicate
from app.core.permissions import check_division, managed_divisions, not_found
from app.models import Division, Subject, SubjectCategory, User
from app.repositories import classes
from app.schemas.classes import SubjectCreate, SubjectUpdate
from app.services import schools


def find(db: Session, admin: User, subject_id: UUID) -> Subject | None:
    subject = db.get(Subject, subject_id)
    visible = subject is not None and subject.school_id == admin.school_id and subject.level in managed_divisions(admin)
    return subject if visible else None


def get(db: Session, admin: User, subject_id: UUID) -> Subject:
    subject = find(db, admin, subject_id)
    if subject is None:
        raise not_found("Subject was not found.", outside_scope=db.get(Subject, subject_id) is not None)
    return subject


def _need_category(level: Division, category: SubjectCategory) -> None:
    if level == Division.JHS and category != SubjectCategory.CORE:
        raise field_problem("category", "INVALID", "Elective categories are only for SHS subjects.")


def _save(db: Session, subject: Subject, values: dict) -> None:
    with (
        refuse_duplicate(db, "uq_subjects_name", "name", "A subject with this name already exists."),
        refuse_duplicate(db, "uq_subjects_code", "code", "A subject with this code already exists."),
    ):
        for name, value in values.items():
            setattr(subject, name, value)
        db.add(subject)


def create(db: Session, admin: User, values: SubjectCreate, trail: Trail) -> Subject:
    schools.lock(db, admin.school_id, trail)
    check_division(admin, values.level, "level")
    _need_category(values.level, values.category)
    subject = Subject(school_id=admin.school_id)
    _save(db, subject, values.model_dump())
    trail.entity_id = subject.id
    trail.success(db)
    return subject


def update(db: Session, admin: User, subject_id: UUID, values: SubjectUpdate, trail: Trail) -> Subject:
    schools.lock(db, admin.school_id, trail)
    subject = get(db, admin, subject_id)
    trail.entity_id = subject.id
    changes = values.model_dump(exclude_unset=True)
    level = changes.get("level", subject.level)
    _need_category(level, changes.get("category", subject.category))
    if level != subject.level:
        check_division(admin, level, "level")
        if classes.is_taken(db, subject.id):
            raise conflict("The level cannot change while classes take this subject.", "level")
    _save(db, subject, changes)
    trail.success(db)
    return subject

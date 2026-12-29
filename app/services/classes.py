"""Classes, and the subjects they take (contract §9.7, §9.10, §10.4, §10.5)."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, field_problem, refuse_duplicate
from app.core.permissions import check_division, not_found
from app.models import AcademicYear, ClassSubject, PeriodStatus, RecordStatus, SchoolClass, User
from app.repositories import calendar, people
from app.schemas.classes import ClassCreate, ClassSubjectCreate, ClassUpdate
from app.services import access, schools, subjects
from app.services.calendar import get_year


def _unique_name(db: Session):
    return refuse_duplicate(db, "uq_classes_name", "name", "This class name is already in use.")


def get(db: Session, user: User, class_id: UUID) -> SchoolClass:
    """For an admin of its division, or a teacher of the class. Only admins reach what changes it."""
    found = db.get(SchoolClass, class_id)
    if found is None or not access.may_read_class(db, user, found):
        raise not_found("Class was not found.", outside_scope=found is not None)
    return found


def year_or_active(db: Session, admin: User, year_id: UUID | None) -> AcademicYear | None:
    return get_year(db, admin, year_id) if year_id else calendar.active(db, admin.school_id)


def create(db: Session, admin: User, values: ClassCreate, trail: Trail) -> SchoolClass:
    schools.lock(db, admin.school_id, trail)  # so its divisions cannot change meanwhile
    check_division(admin, values.level.division, "level")
    school_class = SchoolClass(school_id=admin.school_id, **values.model_dump())
    with _unique_name(db):
        db.add(school_class)
    trail.entity_id = school_class.id
    trail.success(db)
    return school_class


def update(db: Session, admin: User, class_id: UUID, values: ClassUpdate, trail: Trail) -> SchoolClass:
    schools.lock(db, admin.school_id, trail)
    school_class = get(db, admin, class_id)
    trail.entity_id = school_class.id
    if values.status == RecordStatus.INACTIVE and people.has_current_students(db, school_class.id):
        raise conflict("This class still has active students, so it cannot be made inactive.")
    if values.status == RecordStatus.INACTIVE and people.is_next_class(db, school_class.id):
        raise conflict("Students move into this class next year, so it cannot be made inactive.")
    with _unique_name(db):
        for name, value in values.model_dump(exclude_unset=True).items():
            setattr(school_class, name, value)
    trail.success(db)
    return school_class


def add_subject(db: Session, admin: User, values: ClassSubjectCreate, trail: Trail) -> ClassSubject:
    schools.lock(db, admin.school_id, trail)
    school_class = get(db, admin, values.class_id)
    year = get_year(db, admin, values.academic_year_id)
    subject = subjects.find(db, admin, values.subject_id)
    if subject is None or subject.status != RecordStatus.ACTIVE or subject.level != school_class.division:
        raise field_problem("subject_id", "INVALID", "Choose an active subject for this class.")
    if school_class.status != RecordStatus.ACTIVE:
        raise field_problem("class_id", "INVALID", "This class is inactive, so it takes no new subjects.")
    if year.status == PeriodStatus.CLOSED:
        raise conflict(f"{year.name} is closed.")
    taken = ClassSubject(class_id=school_class.id, subject=subject, academic_year_id=year.id)
    with refuse_duplicate(db, "uq_class_subjects", "subject_id", "This class already takes this subject."):
        db.add(taken)
    trail.entity_id = taken.id
    trail.success(db)
    return taken

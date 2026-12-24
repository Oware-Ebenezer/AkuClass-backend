"""Teachers (contract §6.9, §9.4, §10.3).

An admin of one division may not change a teacher who also teaches in the other (§7.5). Nobody teaches anywhere until
assignments exist, so that rule comes with them (backlog B5).
"""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import refuse_duplicate
from app.core.permissions import not_found
from app.models import Role, Teacher, User, UserStatus
from app.schemas.people import TeacherCreate, TeacherUpdate
from app.services import accounts, schools

_OF_TEACHER = {"phone", "staff_number"}


def _unique_number(db: Session):
    message = "This staff number is already used in your school."
    return refuse_duplicate(db, "uq_teachers_staff_number", "staff_number", message)


def get(db: Session, admin: User, teacher_id: UUID) -> Teacher:
    teacher = db.get(Teacher, teacher_id)
    if teacher is None or teacher.school_id != admin.school_id:
        raise not_found("Teacher was not found.", outside_scope=teacher is not None)
    return teacher


def _to_change(db: Session, admin: User, teacher_id: UUID, trail: Trail) -> Teacher:
    schools.lock(db, admin.school_id, trail)
    teacher = get(db, admin, teacher_id)
    accounts.lock(db, teacher.user, teacher.id, trail)
    return teacher


def create(db: Session, admin: User, values: TeacherCreate, trail: Trail) -> Teacher:
    """The account cannot be used until `first_password` gives it a password."""
    school = schools.lock(db, admin.school_id, trail)
    fields = values.model_dump()
    own = {name: fields.pop(name) for name in _OF_TEACHER}
    user = User(role=Role.TEACHER, school=school, password_hash="!", **fields)  # noqa: S106
    teacher = Teacher(user=user, school_id=school.id, **own)
    with _unique_number(db), accounts.unique_email(db):
        db.add(teacher)
    trail.entity_id = teacher.id
    trail.success(db)
    return teacher


def first_password(db: Session, admin: User, teacher_id: UUID, repeat: bool, trail: Trail) -> tuple[Teacher, str]:
    teacher = _to_change(db, admin, teacher_id, trail)
    return teacher, accounts.first_password(db, teacher.user, repeat, trail)


def update(db: Session, admin: User, teacher_id: UUID, values: TeacherUpdate, trail: Trail) -> Teacher:
    teacher = _to_change(db, admin, teacher_id, trail)
    with _unique_number(db), accounts.unique_email(db):
        for name, value in values.model_dump(exclude_unset=True).items():
            setattr(teacher if name in _OF_TEACHER else teacher.user, name, value)
    trail.success(db)
    return teacher


def set_status(db: Session, admin: User, teacher_id: UUID, status: UserStatus, trail: Trail) -> Teacher:
    teacher = _to_change(db, admin, teacher_id, trail)
    accounts.set_status(db, teacher.user, status, trail)
    return teacher


def reset_password(db: Session, admin: User, teacher_id: UUID, trail: Trail) -> tuple[Teacher, str]:
    teacher = _to_change(db, admin, teacher_id, trail)
    return teacher, accounts.reset_password(db, teacher.user, trail)

"""Choosing the class teacher and the subject teachers (contract §9.11, §9.25, §10.4, §10.5)."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, field_problem
from app.core.permissions import not_found
from app.models import (
    AcademicYear,
    ClassSubject,
    ClassTeacher,
    PeriodStatus,
    RecordStatus,
    SchoolClass,
    Teacher,
    TeacherAssignment,
    TeacherAssignmentStatus,
    User,
    UserStatus,
)
from app.repositories import teaching
from app.services import classes, schools, teachers
from app.services.calendar import get_year
from app.services.placement import day_in


def choose_teacher(db: Session, admin: User, teacher_id: UUID, field: str = "teacher_id") -> Teacher:
    teacher = db.get(Teacher, teacher_id)
    if teacher is None or teacher.user.status != UserStatus.ACTIVE or not teachers.may_read(db, admin, teacher):
        raise field_problem(field, "INVALID", "Choose an active teacher.")
    return teacher


def need_open(school_class: SchoolClass, year: AcademicYear) -> None:
    if year.status == PeriodStatus.CLOSED:
        raise conflict(f"{year.name} is closed.")
    if school_class.status != RecordStatus.ACTIVE:
        raise conflict("This class is inactive.")


def set_class_teacher(
    db: Session, admin: User, class_id: UUID, teacher_id: UUID, year_id: UUID, trail: Trail
) -> SchoolClass:
    schools.lock(db, admin.school_id, trail)
    school_class = classes.get(db, admin, class_id)
    trail.entity_id = school_class.id
    year = get_year(db, admin, year_id)
    need_open(school_class, year)
    teacher = choose_teacher(db, admin, teacher_id)
    current = teaching.class_teacher(db, school_class.id, year.id)
    if current is None:
        db.add(ClassTeacher(class_id=school_class.id, academic_year_id=year.id, teacher=teacher))
    else:
        current.teacher = teacher
    db.flush()
    trail.success(db)
    return school_class


def set_subject_teacher(
    db: Session, admin: User, class_subject_id: UUID, teacher_id: UUID | None, trail: Trail
) -> ClassSubject:
    """The assignment of the teacher before is ended and kept, so earlier work keeps who set it."""
    schools.lock(db, admin.school_id, trail)
    item = db.get(ClassSubject, class_subject_id)
    if item is None:
        raise not_found("Subject was not found.")
    school_class = classes.get(db, admin, item.class_id)
    trail.entity_id = item.id
    year = get_year(db, admin, item.academic_year_id)
    need_open(school_class, year)
    teacher = choose_teacher(db, admin, teacher_id) if teacher_id else None
    current = teaching.assignments(db, [item.id]).get(item.id)
    if (current and current.teacher_id) != (teacher and teacher.id):
        day = day_in(year)
        if current:
            current.status, current.end_date = TeacherAssignmentStatus.ENDED, max(day, current.start_date)
            db.flush()  # before the next one, because only one may be active
        if teacher:
            db.add(TeacherAssignment(teacher=teacher, class_subject=item, academic_year_id=year.id, start_date=day))
        db.flush()
    trail.success(db)
    return item

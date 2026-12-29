"""What someone in a school may read (contract §7.5, §7.6): an admin their divisions, a teacher their classes."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.permissions import managed_divisions, school_divisions
from app.models import Division, Role, SchoolClass, User
from app.repositories import calendar, teaching
from app.repositories.teaching import Taught


def own_classes(db: Session, user: User) -> list[Taught]:
    """A teacher's classes in the active year. Nobody else has any."""
    if user.role != Role.TEACHER or user.school is None:
        return []
    teacher, year = teaching.teacher_of(db, user.id), calendar.active(db, user.school_id)
    if teacher is None or year is None:
        return []
    return teaching.classes_of(db, [teacher.id], year.id, school_divisions(user.school.school_type))[teacher.id]


def readable_divisions(db: Session, user: User) -> frozenset[Division]:
    if user.role == Role.TEACHER:
        return frozenset(t.school_class.division for t in own_classes(db, user))
    return managed_divisions(user)


def own_class_ids(db: Session, user: User) -> set[UUID] | None:
    """The only classes a teacher may read. None for an admin, who is limited by division."""
    return {t.school_class.id for t in own_classes(db, user)} if user.role == Role.TEACHER else None


def may_read_class(db: Session, user: User, school_class: SchoolClass) -> bool:
    if school_class.school_id != user.school_id:
        return False
    if user.role == Role.TEACHER:
        return school_class.id in own_class_ids(db, user)
    return school_class.division in managed_divisions(user)


def has_whole_class(db: Session, user: User, class_id: UUID | None) -> bool:
    """§7.6: contact details, attendance and account status are for admins and the class teacher."""
    if user.role != Role.TEACHER:
        return user.role == Role.SCHOOL_ADMIN
    return any(t.school_class.id == class_id and t.is_class_teacher for t in own_classes(db, user))

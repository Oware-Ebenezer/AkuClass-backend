"""Who teaches what (contract §9.11, §9.25). The two tables together say which classes are a teacher's (§7.6)."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import ColumnElement, Subquery, delete, exists, func, select, union, update
from sqlalchemy.orm import Session

from app.models import (
    AcademicYear,
    ClassLevel,
    ClassSubject,
    ClassTeacher,
    SchoolClass,
    Subject,
    Teacher,
    TeacherAssignment,
    TeacherAssignmentStatus,
    TeachingConfirmation,
)

_NOW = TeacherAssignment.status == TeacherAssignmentStatus.ACTIVE


@dataclass
class Taught:
    """One of a teacher's classes in one year."""

    school_class: SchoolClass
    is_class_teacher: bool = False
    assignments: list[TeacherAssignment] = field(default_factory=list)


def levels_of(divisions: Collection[str]) -> list[ClassLevel]:
    return [level for level in ClassLevel if level.division in divisions]


def _pairs(year_id: UUID) -> Subquery:
    """Every teacher with each of their classes in the year."""
    leads = select(ClassTeacher.teacher_id, ClassTeacher.class_id).where(ClassTeacher.academic_year_id == year_id)
    teaches = (
        select(TeacherAssignment.teacher_id, ClassSubject.class_id)
        .join(ClassSubject, ClassSubject.id == TeacherAssignment.class_subject_id)
        .where(TeacherAssignment.academic_year_id == year_id, _NOW)
    )
    return union(leads, teaches).subquery()


def teaches_in(year_id: UUID | None, divisions: Collection[str]) -> ColumnElement[bool]:
    """For a query on teachers: whether they have a class in one of these divisions in the year."""
    if year_id is None:
        return exists().where(ClassTeacher.id.is_(None))  # nobody does
    pairs = _pairs(year_id)
    return exists().where(
        pairs.c.teacher_id == Teacher.id,
        pairs.c.class_id == SchoolClass.id,
        SchoolClass.level.in_(levels_of(divisions)),
    )


def teaches_subject(
    year_id: UUID | None, divisions: Collection[str], *conditions: ColumnElement[bool]
) -> ColumnElement[bool]:
    """For a query on teachers: whether they teach a subject that fits, in these divisions, in the year."""
    return exists().where(
        TeacherAssignment.teacher_id == Teacher.id,
        TeacherAssignment.academic_year_id == year_id,
        _NOW,
        ClassSubject.id == TeacherAssignment.class_subject_id,
        SchoolClass.id == ClassSubject.class_id,
        SchoolClass.level.in_(levels_of(divisions)),
        Subject.id == ClassSubject.subject_id,
        *conditions,
    )


def classes_of(
    db: Session, teacher_ids: Collection[UUID], year_id: UUID | None, divisions: Collection[str]
) -> dict[UUID, list[Taught]]:
    """Each teacher's classes in the year, in order, with the subjects they teach there."""
    found: dict[UUID, dict[UUID, Taught]] = {i: {} for i in teacher_ids}
    if year_id is None or not found:
        return {i: [] for i in found}
    in_divisions = SchoolClass.level.in_(levels_of(divisions))
    leads = (
        select(ClassTeacher.teacher_id, SchoolClass)
        .join(SchoolClass, SchoolClass.id == ClassTeacher.class_id)
        .where(ClassTeacher.teacher_id.in_(found), ClassTeacher.academic_year_id == year_id, in_divisions)
    )
    for teacher_id, school_class in db.execute(leads):
        found[teacher_id][school_class.id] = Taught(school_class, is_class_teacher=True)
    teaches = (
        select(TeacherAssignment, SchoolClass)
        .join(ClassSubject, ClassSubject.id == TeacherAssignment.class_subject_id)
        .join(SchoolClass, SchoolClass.id == ClassSubject.class_id)
        .join(Subject, Subject.id == ClassSubject.subject_id)
        .where(TeacherAssignment.teacher_id.in_(found), TeacherAssignment.academic_year_id == year_id, _NOW)
        .where(in_divisions)
        .order_by(func.lower(Subject.name))
    )
    for assignment, school_class in db.execute(teaches):
        mine = found[assignment.teacher_id]
        mine.setdefault(school_class.id, Taught(school_class)).assignments.append(assignment)
    return {
        teacher_id: sorted(mine.values(), key=lambda t: (t.school_class.level, t.school_class.name.lower()))
        for teacher_id, mine in found.items()
    }


def class_teachers(
    db: Session, class_ids: Iterable[UUID], year_ids: Iterable[UUID]
) -> dict[tuple[UUID, UUID], Teacher]:
    """By class and year."""
    query = select(ClassTeacher).where(
        ClassTeacher.class_id.in_(set(class_ids)), ClassTeacher.academic_year_id.in_(set(year_ids))
    )
    return {(c.class_id, c.academic_year_id): c.teacher for c in db.scalars(query)}


def class_teacher(db: Session, class_id: UUID, year_id: UUID) -> ClassTeacher | None:
    query = select(ClassTeacher).where(ClassTeacher.class_id == class_id, ClassTeacher.academic_year_id == year_id)
    return db.scalar(query)


def assignments(db: Session, class_subject_ids: Collection[UUID]) -> dict[UUID, TeacherAssignment]:
    """Who teaches each class subject now. For a year that is over: who taught it last."""
    query = select(TeacherAssignment).where(TeacherAssignment.class_subject_id.in_(class_subject_ids), _NOW)
    return {a.class_subject_id: a for a in db.scalars(query)}


def teachers_of_subject(db: Session, subject_id: UUID, year_id: UUID, divisions: Collection[str]) -> list[Teacher]:
    query = select(Teacher).where(
        teaches_subject(year_id, divisions, Subject.id == subject_id),
    )
    return sorted(db.scalars(query), key=lambda t: (t.user.last_name.lower(), t.user.first_name.lower()))


def teacher_of(db: Session, user_id: UUID) -> Teacher | None:
    return db.scalar(select(Teacher).where(Teacher.user_id == user_id))


# ---------- preparing a year ----------


def confirmed(db: Session, class_ids: Collection[UUID], year_id: UUID) -> set[UUID]:
    """The classes whose teachers were confirmed for the year, or that were given teachers or subjects one by one."""
    kinds = (TeachingConfirmation, ClassTeacher, ClassSubject)
    each = (select(k.class_id).where(k.class_id.in_(class_ids), k.academic_year_id == year_id) for k in kinds)
    return set(db.scalars(union(*each)))


def clear(db: Session, class_id: UUID, year_id: UUID) -> None:
    """Only for a year that was not opened, or a class without teachers and subjects: nothing depends on them yet."""
    items = select(ClassSubject.id).where(ClassSubject.class_id == class_id, ClassSubject.academic_year_id == year_id)
    db.execute(
        delete(TeacherAssignment).where(TeacherAssignment.class_subject_id.in_(items)),
        execution_options={"synchronize_session": False},
    )
    for kind in (ClassSubject, ClassTeacher, TeachingConfirmation):
        db.execute(delete(kind).where(kind.class_id == class_id, kind.academic_year_id == year_id))


def start(db: Session, year: AcademicYear) -> None:
    """The assignments of a year begin when it does."""
    db.execute(
        update(TeacherAssignment)
        .where(TeacherAssignment.academic_year_id == year.id, _NOW)
        .values(start_date=year.start_date),
        execution_options={"synchronize_session": False},
    )

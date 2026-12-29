from collections.abc import Collection
from uuid import UUID

from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.orm import Session

from app.models import ClassSubject, ClassTeacher, PeriodStatus, RecordStatus, SchoolClass, Subject, Teacher, User
from app.models.calendar import AcademicYear
from app.repositories.people import FULL_NAME
from app.repositories.teaching import levels_of
from app.schemas.classes import ClassFilter, SubjectFilter


def classes(
    school_id: UUID,
    divisions: Collection[str],
    q: ClassFilter,
    year: AcademicYear | None = None,
    only: Collection[UUID] | None = None,
) -> Select[tuple[SchoolClass]]:
    """`year` is for finding a class by its class teacher. `only` limits a teacher to their own classes (§7.6)."""
    if q.division:
        divisions = {q.division} & set(divisions)
    query = select(SchoolClass).where(SchoolClass.school_id == school_id, SchoolClass.level.in_(levels_of(divisions)))
    if only is not None:
        query = query.where(SchoolClass.id.in_(only))
    if q.search:
        columns = (SchoolClass.name, SchoolClass.level)
        found = [c.icontains(q.search, autoescape=True) for c in columns]
        if year:
            found.append(
                exists().where(
                    ClassTeacher.class_id == SchoolClass.id,
                    ClassTeacher.academic_year_id == year.id,
                    Teacher.id == ClassTeacher.teacher_id,
                    User.id == Teacher.user_id,
                    FULL_NAME.icontains(q.search, autoescape=True),
                )
            )
        query = query.where(or_(*found))
    if q.status:
        query = query.where(SchoolClass.status == q.status)
    return query.order_by(SchoolClass.level, func.lower(SchoolClass.name))


def by_id(db: Session, class_ids: Collection[UUID]) -> dict[UUID, SchoolClass]:
    return {c.id: c for c in db.scalars(select(SchoolClass).where(SchoolClass.id.in_(class_ids)))}


def active_divisions(db: Session, school_id: UUID) -> set[str]:
    """The divisions that have an active class."""
    query = select(SchoolClass.level).where(
        SchoolClass.school_id == school_id, SchoolClass.status == RecordStatus.ACTIVE
    )
    return {level.division for level in db.scalars(query.distinct())}


def subjects(school_id: UUID, divisions: Collection[str], q: SubjectFilter) -> Select[tuple[Subject]]:
    if q.level:
        divisions = {q.level} & set(divisions)
    query = select(Subject).where(Subject.school_id == school_id, Subject.level.in_(divisions))
    if q.search:
        columns = (Subject.name, Subject.code, Subject.description)
        query = query.where(or_(*(c.icontains(q.search, autoescape=True) for c in columns)))
    if q.category:
        query = query.where(Subject.category == q.category)
    if q.status:
        query = query.where(Subject.status == q.status)
    return query.order_by(func.lower(Subject.name), Subject.level)


def taking(db: Session, subject_id: UUID, year_id: UUID, divisions: Collection[str]) -> list[SchoolClass]:
    """The classes that take the subject in the year."""
    query = select(SchoolClass).join(ClassSubject, ClassSubject.class_id == SchoolClass.id)
    query = query.where(
        ClassSubject.subject_id == subject_id,
        ClassSubject.academic_year_id == year_id,
        SchoolClass.level.in_(levels_of(divisions)),
    )
    return list(db.scalars(query.order_by(SchoolClass.level, func.lower(SchoolClass.name))))


def class_counts(
    db: Session, subject_ids: Collection[UUID], year_id: UUID, divisions: Collection[str]
) -> dict[UUID, int]:
    query = select(ClassSubject.subject_id, func.count()).join(SchoolClass, ClassSubject.class_id == SchoolClass.id)
    query = query.where(
        ClassSubject.subject_id.in_(subject_ids),
        ClassSubject.academic_year_id == year_id,
        SchoolClass.level.in_(levels_of(divisions)),
    )
    return dict(db.execute(query.group_by(ClassSubject.subject_id)).all())


def is_taken(db: Session, subject_id: UUID) -> bool:
    """In a year that is open or being prepared, by any class of the school."""
    query = select(ClassSubject.id).join(AcademicYear, AcademicYear.id == ClassSubject.academic_year_id)
    query = query.where(ClassSubject.subject_id == subject_id, AcademicYear.status != PeriodStatus.CLOSED)
    return db.scalar(query.limit(1)) is not None


def class_subjects(class_ids: Collection[UUID], year_id: UUID) -> Select[tuple[ClassSubject]]:
    query = select(ClassSubject).join(Subject, Subject.id == ClassSubject.subject_id)
    query = query.where(ClassSubject.class_id.in_(class_ids), ClassSubject.academic_year_id == year_id)
    return query.order_by(func.lower(Subject.name))

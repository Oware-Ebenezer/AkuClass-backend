from collections.abc import Collection
from uuid import UUID

from sqlalchemy import ColumnElement, Select, Subquery, and_, case, exists, false, func, not_, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, aliased, contains_eager

from app.models import (
    AcademicYear,
    ClassLevel,
    Enrollment,
    EnrollmentStatus,
    PeriodStatus,
    SchoolClass,
    Scope,
    Student,
    Subject,
    Teacher,
    Term,
    User,
    UserStatus,
)
from app.repositories.teaching import teaches_in, teaches_subject
from app.schemas.people import RosterQuery, StudentFilter, TeacherFilter

FULL_NAME = func.concat_ws(" ", User.first_name, User.other_names, User.last_name)
_BY_NAME = (func.lower(User.last_name), func.lower(User.first_name))


def _matches(search: str, *columns: ColumnElement) -> ColumnElement[bool]:
    return or_(*(c.icontains(search, autoescape=True) for c in columns))


# ---------- enrollments ----------

# The first of a student's enrollments in this order is the latest one.
_NEWEST_FIRST = (
    AcademicYear.start_date.desc(),
    case((Enrollment.status == EnrollmentStatus.ACTIVE, 0), else_=1),
    Enrollment.start_date.desc(),
    Enrollment.created_at.desc(),
)


def _in(year: AcademicYear) -> list[ColumnElement[bool]]:
    """In the open year only the class a student is in now. In another year the last one they had (§10.2.2)."""
    conditions = [Enrollment.academic_year_id == year.id]
    if year.status == PeriodStatus.ACTIVE:
        conditions.append(Enrollment.status == EnrollmentStatus.ACTIVE)
    return conditions


def _latest_of_each(*conditions: ColumnElement[bool]) -> Subquery:
    """One row for each student: their latest enrollment among those that fit."""
    query = (
        select(Enrollment.id, Enrollment.student_id, Enrollment.class_id, SchoolClass.level)
        .join(SchoolClass, SchoolClass.id == Enrollment.class_id)
        .join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
    )
    return (
        query.where(*conditions)
        .ext(distinct_on(Enrollment.student_id))
        .order_by(Enrollment.student_id, *_NEWEST_FIRST)
        .subquery()
    )


def enrollments_of(db: Session, student_id: UUID) -> list[Enrollment]:
    """Newest first."""
    query = select(Enrollment).join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
    return list(db.scalars(query.where(Enrollment.student_id == student_id).order_by(*_NEWEST_FIRST)))


def latest(
    db: Session, student_ids: Collection[UUID], year: AcademicYear | None = None, before: AcademicYear | None = None
) -> dict[UUID, Enrollment]:
    """Each student's latest enrollment, in all years, in one year, or before one year."""
    query = select(Enrollment).join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
    query = query.where(Enrollment.student_id.in_(student_ids))
    if year:
        query = query.where(*_in(year))
    if before:
        query = query.where(AcademicYear.start_date < before.start_date)
    query = query.ext(distinct_on(Enrollment.student_id)).order_by(Enrollment.student_id, *_NEWEST_FIRST)
    return {e.student_id: e for e in db.scalars(query)}


def class_sizes(db: Session, class_ids: Collection[UUID], year: AcademicYear | None) -> dict[UUID, int]:
    if not year:
        return {}
    here = _latest_of_each(*_in(year))
    query = select(here.c.class_id, func.count()).where(here.c.class_id.in_(class_ids)).group_by(here.c.class_id)
    return dict(db.execute(query).all())


def enrolled(db: Session, year: AcademicYear, class_id: UUID | None = None) -> list[Enrollment]:
    """The class each student had in the year, or those of one class. By name, with the student."""
    here = _latest_of_each(*_in(year))
    query = (
        select(Enrollment)
        .join(here, here.c.id == Enrollment.id)
        .join(Student, Student.id == Enrollment.student_id)
        .join(User, User.id == Student.user_id)
        .options(contains_eager(Enrollment.student).contains_eager(Student.user))
    )
    if class_id:
        query = query.where(Enrollment.class_id == class_id)
    return list(db.scalars(query.order_by(*_BY_NAME, Enrollment.id)))


def decided_counts(db: Session, class_ids: Collection[UUID], last: AcademicYear, year: AcademicYear) -> dict[UUID, int]:
    """How many of last year's students have an outcome, or were given a class in the new year without one."""
    here, new = _latest_of_each(*_in(last)), aliased(Enrollment)
    placed = exists().where(new.student_id == here.c.student_id, new.academic_year_id == year.id)
    query = select(here.c.class_id, func.count()).join(Enrollment, Enrollment.id == here.c.id)
    query = query.where(here.c.class_id.in_(class_ids), or_(Enrollment.outcome.is_not(None), placed))
    return dict(db.execute(query.group_by(here.c.class_id)).all())


def is_next_class(db: Session, class_id: UUID) -> bool:
    """Whether a student will move into the class when the next year opens."""
    query = select(Enrollment.id).where(
        Enrollment.next_class_id == class_id, Enrollment.status == EnrollmentStatus.ACTIVE
    )
    return db.scalar(query.limit(1)) is not None


def has_current_students(db: Session, class_id: UUID) -> bool:
    """Whether someone who is not INACTIVE is in the class in the open year, or will be in a year to come."""
    query = (
        select(Enrollment.id)
        .join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
        .join(Student, Student.id == Enrollment.student_id)
        .join(User, User.id == Student.user_id)
        .where(
            Enrollment.class_id == class_id,
            Enrollment.status == EnrollmentStatus.ACTIVE,
            AcademicYear.status != PeriodStatus.CLOSED,
            User.status != UserStatus.INACTIVE,
        )
    )
    return db.scalar(query.limit(1)) is not None


def outside(db: Session, year_id: UUID, start, end) -> bool:
    """Whether an enrollment of the year starts outside these dates."""
    query = select(Enrollment.id).where(
        Enrollment.academic_year_id == year_id, or_(Enrollment.start_date < start, Enrollment.start_date > end)
    )
    return db.scalar(query.limit(1)) is not None


def end_before(db: Session, year: AcademicYear) -> None:
    """Ends what is still open in the years before this one."""
    earlier = select(AcademicYear.id).where(
        AcademicYear.school_id == year.school_id, AcademicYear.start_date < year.start_date
    )
    last_day = select(AcademicYear.end_date).where(AcademicYear.id == Enrollment.academic_year_id).scalar_subquery()
    db.execute(
        update(Enrollment)
        .where(Enrollment.academic_year_id.in_(earlier), Enrollment.status == EnrollmentStatus.ACTIVE)
        .values(status=EnrollmentStatus.ENDED, end_date=func.greatest(last_day, Enrollment.start_date))
        .execution_options(synchronize_session=False)
    )


# ---------- students ----------


def student_of(db: Session, user_id: UUID) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def _students(school_id: UUID) -> Select[tuple[Student]]:
    return (select(Student).join(User, User.id == Student.user_id).options(contains_eager(Student.user))).where(
        Student.school_id == school_id
    )


def students(
    school_id: UUID,
    divisions: Collection[str],
    q: StudentFilter,
    active: AcademicYear | None,
    year: AcademicYear | None,
) -> Select[tuple[Student]]:
    """§10.2, §10.4. Current students belong to the division of their latest enrollment.

    For another year than the active one: those who were in a class then, in the division they were in then.
    """
    levels = [x for x in ClassLevel if x.division in divisions]
    query = _students(school_id)
    of_school = SchoolClass.school_id == school_id
    if year and year is not active and not q.moved_on:
        place = here = _latest_of_each(of_school, *_in(year))
        query = query.join(here, here.c.student_id == Student.id)
    else:
        place = _latest_of_each(of_school)
        query = query.join(place, place.c.student_id == Student.id)
        here = _latest_of_each(of_school, *_in(active)) if active else None
        if q.class_id and here is not None:
            query = query.join(here, here.c.student_id == Student.id)
    if q.moved_on:
        was_here = exists().where(
            Enrollment.student_id == Student.id, Enrollment.class_id == SchoolClass.id, SchoolClass.level.in_(levels)
        )
        query = query.where(place.c.level.not_in(levels), was_here)
    else:
        query = query.where(place.c.level.in_(levels))
    if q.division:
        query = query.where(place.c.level.in_([x for x in ClassLevel if x.division == q.division]))
    if q.class_id:
        query = query.where(here.c.class_id == q.class_id if here is not None else false())
    if q.status:
        query = query.where(User.status == q.status)
    if q.search:
        query = query.where(_matches(q.search, FULL_NAME, Student.admission_number))
    return query.order_by(*_BY_NAME, Student.id)


def count(db: Session, query: Select) -> int:
    return db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))


def enrolled_in(query: Select[tuple[Student]], terms: Collection[Term]) -> Select[tuple[Student]]:
    """Of these students, those who joined a class while one of the terms ran."""
    joined = [
        and_(
            Enrollment.academic_year_id == t.academic_year_id,
            Enrollment.start_date.between(t.start_date, t.end_date),
            SchoolClass.level.in_([x for x in ClassLevel if x.division == t.division]),
        )
        for t in terms
    ]
    here = exists().where(
        Enrollment.student_id == Student.id, Enrollment.class_id == SchoolClass.id, or_(false(), *joined)
    )
    return query.where(here)


def roster(school_class: SchoolClass, year: AcademicYear, q: RosterQuery) -> Select[tuple[Student]]:
    here = _latest_of_each(*_in(year))
    query = _students(school_class.school_id).join(here, here.c.student_id == Student.id)
    query = query.where(here.c.class_id == school_class.id)
    if q.gender:
        query = query.where(Student.gender == q.gender)
    if q.search:
        query = query.where(_matches(q.search, FULL_NAME, Student.admission_number))
    return query.order_by(*_BY_NAME, Student.id)


# ---------- teachers ----------


def teachers(
    school_id: UUID,
    in_school: Collection[str],
    managed: Collection[str],
    q: TeacherFilter,
    active: AcademicYear | None,
    year: AcademicYear | None,
) -> Select[tuple[Teacher]]:
    """§7.5: those who teach in a managed division now, and those who teach nowhere.

    What they are searched and filtered by is what they teach in `year`.
    """
    query = select(Teacher).join(User, User.id == Teacher.user_id).options(contains_eager(Teacher.user))
    query = query.where(Teacher.school_id == school_id)
    if active and set(managed) != set(in_school):
        query = query.where(or_(teaches_in(active.id, managed), not_(teaches_in(active.id, in_school))))
    year_id = year.id if year else None
    if q.level:
        for division in in_school:
            here = teaches_in(year_id, [division])
            query = query.where(here if q.level in (Scope.BOTH, division) else not_(here))
        if q.level == Scope.BOTH and len(in_school) < 2 or q.level != Scope.BOTH and q.level not in in_school:
            query = query.where(false())
    if q.subject_id:
        query = query.where(teaches_subject(year_id, managed, Subject.id == q.subject_id))
    if q.status:
        query = query.where(User.status == q.status)
    if q.search:
        subject = teaches_subject(year_id, managed, Subject.name.icontains(q.search, autoescape=True))
        query = query.where(or_(_matches(q.search, FULL_NAME, Teacher.staff_number), subject))
    return query.order_by(*_BY_NAME, Teacher.id)

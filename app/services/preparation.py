"""Deciding what continues from the year before: students and teachers, class by class (contract §9.8, §10.21).

An outcome is stored on last year's enrollment and shown to others only once the new year is open. The teachers and
subjects of a class are stored for the new year at once, because teachers' access follows the active year (§7.6).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import ApiError, conflict, field_problem
from app.core.permissions import managed_divisions, not_found
from app.models import (
    AcademicYear,
    ClassLevel,
    ClassSubject,
    ClassTeacher,
    Enrollment,
    Outcome,
    PeriodStatus,
    RecordStatus,
    SchoolClass,
    Subject,
    TeacherAssignment,
    TeachingConfirmation,
    User,
    UserStatus,
)
from app.repositories import classes as class_queries
from app.repositories import people, teaching
from app.schemas.classes import ClassFilter
from app.schemas.common import FieldError
from app.schemas.preparation import StudentOutcome, TeachingPlan
from app.services import classes, placement, schools, subjects
from app.services.calendar import get_year
from app.services.teaching import choose_teacher, need_open

_STAYS = (Outcome.PROMOTED, Outcome.REPEATED)


def _years(db: Session, admin: User, year_id: UUID) -> tuple[AcademicYear, AcademicYear | None]:
    year = get_year(db, admin, year_id)
    return year, placement.previous_year(db, year)


def _next_level(level: ClassLevel) -> ClassLevel | None:
    """One up in the same division. None for JHS 3 and SHS 3."""
    levels = [x for x in ClassLevel if x.division == level.division]
    return next(iter(levels[levels.index(level) + 1 :]), None)


# ---------- progress ----------


@dataclass(frozen=True)
class Progress:
    school_class: SchoolClass
    students: int
    decided: int
    confirmed: bool


def progress(db: Session, admin: User, year_id: UUID) -> tuple[AcademicYear, AcademicYear | None, list[Progress]]:
    year, last = _years(db, admin, year_id)
    rows = list(db.scalars(class_queries.classes(admin.school_id, managed_divisions(admin), ClassFilter())))
    ids = [c.id for c in rows]
    sizes = people.class_sizes(db, ids, last)
    decided = people.decided_counts(db, ids, last, year) if last else {}
    confirmed = teaching.confirmed(db, ids, year.id)
    return (
        year,
        last,
        [
            # An inactive class takes no teachers, so there is nothing left to confirm.
            Progress(c, sizes.get(c.id, 0), decided.get(c.id, 0), c.id in confirmed or c.status != RecordStatus.ACTIVE)
            for c in rows
            if c.status == RecordStatus.ACTIVE or sizes.get(c.id)
        ],
    )


# ---------- students ----------


@dataclass(frozen=True)
class Choice:
    outcome: Outcome
    next_class: SchoolClass | None


@dataclass(frozen=True)
class Candidate:
    enrollment: Enrollment
    suggested: Choice
    saved: Choice | None


def _section(c: SchoolClass) -> str:
    """What tells it apart from others of its level: "A" for JHS 1A, also when the section was not filled in."""
    return (c.section or c.name.removeprefix(c.level)).strip().lower()


def _suggest(last: Enrollment, now: Enrollment | None, active: Iterable[SchoolClass]) -> Choice:
    level, up = last.school_class.level, _next_level(last.school_class.level)
    if now and now.school_class.level in (level, up):  # an admin already placed them
        return Choice(Outcome.REPEATED if now.school_class.level == level else Outcome.PROMOTED, now.school_class)
    if last.student.user.status != UserStatus.ACTIVE:
        return Choice(Outcome.LEFT, None)
    if up is None:
        return Choice(Outcome.COMPLETED, None)
    same = [c for c in active if c.level == up and _section(c) == _section(last.school_class)]
    return Choice(Outcome.PROMOTED, same[0] if len(same) == 1 else None)


def candidates(db: Session, admin: User, year_id: UUID, class_id: UUID) -> list[Candidate]:
    year, last = _years(db, admin, year_id)
    school_class = classes.get(db, admin, class_id)
    if last is None:
        return []
    every = {
        c.id: c for c in db.scalars(class_queries.classes(admin.school_id, managed_divisions(admin), ClassFilter()))
    }
    active = [c for c in every.values() if c.status == RecordStatus.ACTIVE]
    rows = people.enrolled(db, last, school_class.id)
    here = people.latest(db, [e.student_id for e in rows], year)
    return [
        Candidate(
            e,
            _suggest(e, here.get(e.student_id), active),
            Choice(e.outcome, every.get(e.next_class_id)) if e.outcome else None,
        )
        for e in rows
    ]


def _fits(admin: User, values: StudentOutcome, last: Enrollment, to: SchoolClass | None) -> bool:
    level = last.school_class.level
    if values.outcome not in _STAYS:
        return values.next_class_id is None and (values.outcome == Outcome.LEFT or _next_level(level) is None)
    wanted = level if values.outcome == Outcome.REPEATED else _next_level(level)
    return (
        to is not None
        and to.school_id == admin.school_id
        and to.status == RecordStatus.ACTIVE
        and wanted is not None
        and to.level == wanted
    )


def save_outcomes(db: Session, admin: User, year_id: UUID, values: list[StudentOutcome], trail: Trail) -> None:
    """All of them or none. In an open year they take effect at once.

    A student with a register or a result in the new year is refused here, once those exist (backlog B6, B7).
    """
    schools.lock(db, admin.school_id, trail)
    year, last = _years(db, admin, year_id)
    trail.entity_id = year.id
    if year.status == PeriodStatus.CLOSED:
        raise conflict(f"{year.name} is closed.")
    if last is None:
        raise conflict(f"No year before {year.name} has been opened yet, so there are no students to move.")
    enrolled = {e.student_id: e for e in people.enrolled(db, last)}
    targets = class_queries.by_id(db, {v.next_class_id for v in values if v.next_class_id})
    mine, wrong, seen = managed_divisions(admin), [], set()
    for i, v in enumerate(values):
        e = enrolled.get(v.student_id)
        if e is None or e.school_class.division not in mine:
            raise not_found("Student was not found.", outside_scope=e is not None)
        if v.student_id in seen:
            wrong.append((f"students.{i}.student_id", "This student is in the list twice."))
        elif not _fits(admin, v, e, targets.get(v.next_class_id)):
            name = e.student.user.display_name
            wrong.append((f"students.{i}.next_class_id", f"Choose where {name} goes next."))
        seen.add(v.student_id)
    if wrong:
        details = [FieldError(field=field, code="INVALID", message=message) for field, message in wrong]
        raise ApiError(422, "VALIDATION_ERROR", wrong[0][1], details)

    changed = []
    for v in values:
        e = enrolled[v.student_id]
        if (e.outcome, e.next_class_id) != (v.outcome, v.next_class_id):
            e.outcome, e.next_class_id = v.outcome, v.next_class_id
            changed.append(e)
    if year.status == PeriodStatus.ACTIVE:
        here = people.latest(db, [e.student_id for e in changed], year)
        for e in changed:
            now = here.get(e.student_id)
            if e.next_class_id and now and now.school_class.division != e.school_class.division:
                division, name = now.school_class.division, e.student.user.display_name
                raise conflict(f"{name} already has a class in {division}, so they cannot be placed here.")
        placement.place(db, changed, year, placement.day_in(year))
    db.flush()
    trail.success(db)


# ---------- teachers ----------


@dataclass(frozen=True)
class Plan:
    class_teacher_id: UUID | None
    subjects: list[tuple[UUID, UUID | None]]


def plan(
    db: Session, admin: User, year_id: UUID, class_id: UUID
) -> tuple[SchoolClass, AcademicYear | None, Plan | None]:
    """The class, the year before, and what is confirmed for the new year."""
    year, last = _years(db, admin, year_id)
    school_class = classes.get(db, admin, class_id)
    if not teaching.confirmed(db, [school_class.id], year.id):
        return school_class, last, None
    items = list(db.scalars(class_queries.class_subjects([school_class.id], year.id)))
    now, lead = teaching.assignments(db, [i.id for i in items]), teaching.class_teacher(db, school_class.id, year.id)
    chosen = [(i.subject_id, now[i.id].teacher_id if i.id in now else None) for i in items]
    return school_class, last, Plan(lead and lead.teacher_id, chosen)


def _subject(db: Session, admin: User, subject_id: UUID, school_class: SchoolClass, field: str) -> Subject:
    subject = subjects.find(db, admin, subject_id)
    if subject is None or subject.status != RecordStatus.ACTIVE or subject.level != school_class.division:
        raise field_problem(field, "INVALID", "Choose an active subject for this class.")
    return subject


def save_teaching(db: Session, admin: User, year_id: UUID, values: TeachingPlan, trail: Trail) -> None:
    """Replaces what was chosen for the class. In an open year only once, because work may depend on it from then on."""
    schools.lock(db, admin.school_id, trail)
    year = get_year(db, admin, year_id)
    trail.entity_id = year.id
    school_class = classes.get(db, admin, values.class_id)
    need_open(school_class, year)
    if year.status == PeriodStatus.ACTIVE and teaching.confirmed(db, [school_class.id], year.id):
        raise conflict("This class already has its teachers. Change them on the class page.")
    lead = choose_teacher(db, admin, values.class_teacher_id, "class_teacher_id") if values.class_teacher_id else None
    chosen = []
    for i, s in enumerate(values.subjects):
        if any(s.subject_id == before.subject_id for before in values.subjects[:i]):
            raise field_problem(f"subjects.{i}.subject_id", "DUPLICATE", "This subject is in the list twice.")
        subject = _subject(db, admin, s.subject_id, school_class, f"subjects.{i}.subject_id")
        field = f"subjects.{i}.teacher_id"
        chosen.append((subject, choose_teacher(db, admin, s.teacher_id, field) if s.teacher_id else None))

    teaching.clear(db, school_class.id, year.id)
    db.add(TeachingConfirmation(class_id=school_class.id, academic_year_id=year.id))
    if lead:
        db.add(ClassTeacher(class_id=school_class.id, academic_year_id=year.id, teacher=lead))
    day = placement.day_in(year)
    for subject, teacher in chosen:
        item = ClassSubject(class_id=school_class.id, subject=subject, academic_year_id=year.id)
        db.add(item)
        if teacher:
            db.add(TeacherAssignment(teacher=teacher, class_subject=item, academic_year_id=year.id, start_date=day))
    db.flush()
    trail.success(db)

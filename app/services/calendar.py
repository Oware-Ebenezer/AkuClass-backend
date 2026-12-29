"""Academic years and terms (contract §9.5, §9.6, §10.17).

Every change takes the lock of the school first, so two admins cannot make dates overlap or open two periods at once.
"""

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import ApiError, conflict, field_problem, refuse_duplicate
from app.core.permissions import (
    check_division,
    managed_divisions,
    need_whole_school,
    not_found,
    school_divisions,
)
from app.models import AcademicYear, PeriodStatus, Term, User
from app.repositories import calendar, people
from app.schemas.calendar import DatesUpdate, TermCreate, YearCreate
from app.services import placement, schools


def _day(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def _unique_name(db: Session):
    message = "An academic year with this name already exists."
    return refuse_duplicate(db, "uq_academic_years_name", "name", message)


def get_year(db: Session, admin: User, year_id: UUID) -> AcademicYear:
    year = db.get(AcademicYear, year_id)
    if year is None or year.school_id != admin.school_id:
        raise not_found("Academic year was not found.", outside_scope=year is not None)
    return year


def get_term(db: Session, admin: User, term_id: UUID) -> Term:
    term = calendar.term(db, term_id)
    if term is None or term.year.school_id != admin.school_id or term.division not in managed_divisions(admin):
        raise not_found("Term was not found.", outside_scope=term is not None)
    return term


def _year_to_change(db: Session, admin: User, year_id: UUID, trail: Trail) -> AcademicYear:
    schools.lock(db, admin.school_id, trail)
    need_whole_school(admin)
    year = get_year(db, admin, year_id)
    trail.entity_id = year.id
    return year


def _term_to_change(db: Session, admin: User, term_id: UUID, trail: Trail) -> Term:
    schools.lock(db, admin.school_id, trail)
    term = get_term(db, admin, term_id)
    trail.entity_id = term.id
    return term


def _terms(admin: User, year: AcademicYear) -> list[Term]:
    """Without those of a division the school no longer has."""
    return [t for t in year.terms if t.division in school_divisions(admin.school.school_type)]


def _need_free_dates(start: date, end: date, others: list[AcademicYear] | list[Term]) -> None:
    if end <= start:
        raise field_problem("end_date", "INVALID", "The last day must be after the first day.")
    for other in others:
        if start <= other.end_date and other.start_date <= end:
            raise field_problem("start_date", "INVALID", f"These dates overlap {other.name}.")


def _need_inside(year: AcademicYear, start: date, end: date) -> None:
    if start < year.start_date:
        raise field_problem("start_date", "INVALID", f"{year.name} starts on {_day(year.start_date)}.")
    if end > year.end_date:
        raise field_problem("end_date", "INVALID", f"{year.name} ends on {_day(year.end_date)}.")


# ---------- years ----------


def create_year(db: Session, admin: User, values: YearCreate, trail: Trail) -> AcademicYear:
    schools.lock(db, admin.school_id, trail)
    need_whole_school(admin)
    _need_free_dates(values.start_date, values.end_date, calendar.of_school(db, admin.school_id))
    year = AcademicYear(school_id=admin.school_id, terms=[], **values.model_dump())
    with _unique_name(db):
        db.add(year)
    trail.entity_id = year.id
    trail.success(db)
    return year


def update_year(db: Session, admin: User, year_id: UUID, values: DatesUpdate, trail: Trail) -> AcademicYear:
    """Registers count for RECORDS_OUTSIDE_DATES too, once they exist (backlog B6)."""
    year = _year_to_change(db, admin, year_id, trail)
    if year.status == PeriodStatus.CLOSED:
        raise conflict("Open this year again before changing it.")
    start, end = values.start_date or year.start_date, values.end_date or year.end_date
    _need_free_dates(start, end, [y for y in calendar.of_school(db, admin.school_id) if y is not year])
    for term in _terms(admin, year):
        if term.start_date < start or term.end_date > end:
            field = "start_date" if term.start_date < start else "end_date"
            raise field_problem(field, "INVALID", f"{term.division} {term.name} would fall outside the year.")
    moved = (start, end) != (year.start_date, year.end_date)
    if moved and not values.confirm_records_outside and people.outside(db, year.id, start, end):
        message = "Some enrollments already recorded fall outside these dates. They are kept if you save."
        raise ApiError(409, "RECORDS_OUTSIDE_DATES", message)
    with _unique_name(db):
        year.name, year.start_date, year.end_date = values.name or year.name, start, end
    trail.success(db)
    return year


def open_year(db: Session, admin: User, year_id: UUID, trail: Trail) -> AcademicYear:
    """What was prepared for the year takes effect here (§10.21), only the first time it is opened."""
    year = _year_to_change(db, admin, year_id, trail)
    years = calendar.of_school(db, admin.school_id)
    if active := next((y for y in years if y.status == PeriodStatus.ACTIVE), None):
        message = f"Close {active.name} first. Only one academic year can be open."
        raise conflict("This year is already open." if active is year else message)
    later = [y for y in years if y.start_date > year.start_date and y.status != PeriodStatus.PLANNED]
    if year.status == PeriodStatus.CLOSED and later:
        raise conflict("A later year has been opened, so this one stays closed.")
    first_time, year.status = year.status == PeriodStatus.PLANNED, PeriodStatus.ACTIVE
    people.end_before(db, year)
    if first_time and not later:
        placement.start(db, year)
    trail.success(db)
    return year


def close_year(db: Session, admin: User, year_id: UUID, trail: Trail) -> AcademicYear:
    year = _year_to_change(db, admin, year_id, trail)
    if year.status != PeriodStatus.ACTIVE:
        raise conflict("This year is not open.")
    if running := [t for t in _terms(admin, year) if t.status == PeriodStatus.ACTIVE]:
        raise conflict(f"Close {' and '.join(f'{t.division} {t.name}' for t in running)} first.")
    for term in year.terms:  # what is left belongs to a division the school no longer has
        if term.status == PeriodStatus.ACTIVE:
            term.status = PeriodStatus.CLOSED
    year.status = PeriodStatus.CLOSED
    trail.success(db)
    return year


def delete_year(db: Session, admin: User, year_id: UUID, trail: Trail) -> None:
    year = _year_to_change(db, admin, year_id, trail)
    last = placement.previous_year(db, year) if year.status == PeriodStatus.PLANNED else None
    if calendar.has_records(db, year.id) or (last and calendar.has_outcomes(db, last.id)):
        raise conflict("This year has records, so it cannot be deleted.")
    db.delete(year)
    trail.success(db)


# ---------- terms ----------


def create_term(db: Session, admin: User, year_id: UUID, values: TermCreate, trail: Trail) -> Term:
    schools.lock(db, admin.school_id, trail)
    year = get_year(db, admin, year_id)
    check_division(admin, values.division, "division")
    if year.status == PeriodStatus.CLOSED:
        raise conflict("This year is closed.")
    _need_free_dates(values.start_date, values.end_date, [t for t in year.terms if t.division == values.division])
    _need_inside(year, values.start_date, values.end_date)
    term = Term(year=year, **values.model_dump())
    message = "This term already exists. Load the page again."
    with refuse_duplicate(db, "uq_terms_academic_year_id_division_sequence", "sequence", message):
        db.add(term)
    trail.entity_id = term.id
    trail.success(db)
    return term


def update_term(db: Session, admin: User, term_id: UUID, values: DatesUpdate, trail: Trail) -> Term:
    """RECORDS_OUTSIDE_DATES comes with registers (backlog B6)."""
    term = _term_to_change(db, admin, term_id, trail)
    if term.year.status == PeriodStatus.CLOSED:
        raise conflict("This year is closed. Open it again before changing its terms.")
    start, end = values.start_date or term.start_date, values.end_date or term.end_date
    others = [t for t in term.year.terms if t.division == term.division and t is not term]
    _need_free_dates(start, end, others)
    _need_inside(term.year, start, end)
    term.name, term.start_date, term.end_date = values.name or term.name, start, end
    trail.success(db)
    return term


def open_term(db: Session, admin: User, term_id: UUID, trail: Trail) -> Term:
    """Teachers are told here, once notifications exist (§9.22, backlog B10)."""
    term = _term_to_change(db, admin, term_id, trail)
    if term.year.status != PeriodStatus.ACTIVE:
        raise conflict(f"Open {term.year.name} first.")
    same = [t for t in term.year.terms if t.division == term.division]
    if active := next((t for t in same if t.status == PeriodStatus.ACTIVE), None):
        message = f"Close {active.name} first. Only one {term.division} term can be open."
        raise conflict("This term is already open." if active is term else message)
    later = [t for t in same if t.sequence > term.sequence and t.status != PeriodStatus.PLANNED]
    if term.status == PeriodStatus.CLOSED and later:
        raise conflict("A later term has been opened, so this one stays closed. You can still correct its results.")
    term.status = PeriodStatus.ACTIVE
    trail.success(db)
    return term


def close_term(db: Session, admin: User, term_id: UUID, trail: Trail) -> Term:
    """The grading settings are kept with the term here, once they exist (§9.18, backlog B7)."""
    term = _term_to_change(db, admin, term_id, trail)
    if term.status != PeriodStatus.ACTIVE:
        raise conflict("This term is not open.")
    term.status = PeriodStatus.CLOSED
    trail.success(db)
    return term


def delete_term(db: Session, admin: User, term_id: UUID, trail: Trail) -> None:
    """A term with a register or a result is refused here, once those exist (§9.6, backlog B6, B7)."""
    term = _term_to_change(db, admin, term_id, trail)
    db.delete(term)
    trail.success(db)

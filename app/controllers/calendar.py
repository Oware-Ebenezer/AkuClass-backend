from collections.abc import Callable
from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.idempotency import Once
from app.core.permissions import managed_divisions
from app.models import AcademicYear, ClassSubject, PeriodStatus, RecordStatus, Term, User
from app.repositories import calendar as repository
from app.repositories import classes
from app.schemas.calendar import (
    ClassTeaching,
    ClosingCheck,
    DatesUpdate,
    SubjectTeaching,
    TermCreate,
    TermData,
    YearCreate,
    YearData,
)
from app.schemas.classes import ClassFilter
from app.schemas.common import DataResponse, Named
from app.services import calendar


def _year(admin: User, year: AcademicYear) -> YearData:
    """With the terms of the divisions the admin manages."""
    mine = sorted(
        (t for t in year.terms if t.division in managed_divisions(admin)), key=lambda t: (t.division, t.sequence)
    )
    return YearData(
        id=year.id,
        name=year.name,
        start_date=year.start_date,
        end_date=year.end_date,
        status=year.status,
        terms=[TermData.model_validate(t) for t in mine],
    )


def index(db: Session, admin: User, status: PeriodStatus | None) -> DataResponse[list[YearData]]:
    return DataResponse(data=[_year(admin, y) for y in repository.of_school(db, admin.school_id, status)])


def create_year(db: Session, admin: User, body: YearCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=_year(admin, calendar.create_year(db, admin, body, trail))))


def update_year(db: Session, admin: User, year_id: UUID, body: DatesUpdate, trail: Trail) -> DataResponse[YearData]:
    year = calendar.update_year(db, admin, year_id, body, trail)
    db.commit()
    return DataResponse(data=_year(admin, year))


YearChange = Callable[[Session, User, UUID, Trail], AcademicYear]
TermChange = Callable[[Session, User, UUID, Trail], Term]


def change_year(db: Session, admin: User, year_id: UUID, change: YearChange, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=_year(admin, change(db, admin, year_id, trail))), status=200)


def delete_year(db: Session, admin: User, year_id: UUID, trail: Trail) -> Response:
    calendar.delete_year(db, admin, year_id, trail)
    db.commit()
    return Response(status_code=204)


def _term(term: Term) -> DataResponse[TermData]:
    return DataResponse(data=TermData.model_validate(term))


def create_term(db: Session, admin: User, year_id: UUID, body: TermCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: _term(calendar.create_term(db, admin, year_id, body, trail)))


def update_term(db: Session, admin: User, term_id: UUID, body: DatesUpdate, trail: Trail) -> DataResponse[TermData]:
    term = calendar.update_term(db, admin, term_id, body, trail)
    db.commit()
    return _term(term)


def change_term(db: Session, admin: User, term_id: UUID, change: TermChange, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: _term(change(db, admin, term_id, trail)), status=200)


def delete_term(db: Session, admin: User, term_id: UUID, trail: Trail) -> Response:
    calendar.delete_term(db, admin, term_id, trail)
    db.commit()
    return Response(status_code=204)


def closing_check(db: Session, admin: User, term_id: UUID) -> DataResponse[ClosingCheck]:
    """Lists classes with students only. No class has any until enrollments exist; filled in with results (B7)."""
    calendar.get_term(db, admin, term_id)
    return DataResponse(data=ClosingCheck(missing_results=[], not_released=[]))


def teaching(db: Session, admin: User, term_id: UUID) -> DataResponse[list[ClassTeaching]]:
    """No class or subject has a teacher until teachers exist (backlog B5)."""
    term = calendar.get_term(db, admin, term_id)
    only = ClassFilter(division=term.division, status=RecordStatus.ACTIVE)
    rows = list(db.scalars(classes.classes(admin.school_id, managed_divisions(admin), only)))
    taken: dict[UUID, list[ClassSubject]] = {c.id: [] for c in rows}
    for item in db.scalars(classes.class_subjects(list(taken), term.academic_year_id)):
        taken[item.class_id].append(item)
    return DataResponse(
        data=[
            ClassTeaching(
                school_class=Named.model_validate(c),
                class_teacher=None,
                subjects=[SubjectTeaching(subject=Named.model_validate(s.subject), teacher=None) for s in taken[c.id]],
            )
            for c in rows
        ]
    )

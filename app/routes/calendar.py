"""Contract §10.17, and `GET /terms/{term_id}/teaching` of §10.21."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import calendar
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import SchoolAdmin, SchoolStaff
from app.schemas.calendar import (
    ClassTeaching,
    ClosingCheck,
    DatesUpdate,
    TermCreate,
    TermData,
    YearCreate,
    YearData,
    YearQuery,
)
from app.schemas.common import DataResponse
from app.services import calendar as service

router = APIRouter(tags=["Academic years"])
Year = DataResponse[YearData]
OneTerm = DataResponse[TermData]


@router.get("/academic-years")
def index(user: SchoolStaff, db: Db, query: Annotated[YearQuery, Query()]) -> DataResponse[list[YearData]]:
    return calendar.index(db, user, query.status)


@router.post("/academic-years", status_code=201, response_model=Year, dependencies=[audited("academic_year.create")])
def create_year(admin: SchoolAdmin, body: YearCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return calendar.create_year(db, admin, body, once, trail)


@router.patch("/academic-years/{year_id}", dependencies=[audited("academic_year.update")])
def update_year(admin: SchoolAdmin, year_id: UUID, body: DatesUpdate, db: Db, trail: CurrentTrail) -> Year:
    return calendar.update_year(db, admin, year_id, body, trail)


@router.post("/academic-years/{year_id}/open", response_model=Year, dependencies=[audited("academic_year.open")])
def open_year(admin: SchoolAdmin, year_id: UUID, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return calendar.change_year(db, admin, year_id, service.open_year, once, trail)


@router.post("/academic-years/{year_id}/close", response_model=Year, dependencies=[audited("academic_year.close")])
def close_year(admin: SchoolAdmin, year_id: UUID, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return calendar.change_year(db, admin, year_id, service.close_year, once, trail)


@router.delete("/academic-years/{year_id}", status_code=204, dependencies=[audited("academic_year.delete")])
def delete_year(admin: SchoolAdmin, year_id: UUID, db: Db, trail: CurrentTrail) -> Response:
    return calendar.delete_year(db, admin, year_id, trail)


@router.post(
    "/academic-years/{year_id}/terms",
    status_code=201,
    response_model=OneTerm,
    dependencies=[audited("term.create")],
)
def create_term(
    admin: SchoolAdmin, year_id: UUID, body: TermCreate, db: Db, once: SaveOnce, trail: CurrentTrail
) -> Response:
    return calendar.create_term(db, admin, year_id, body, once, trail)


@router.patch("/terms/{term_id}", dependencies=[audited("term.update")])
def update_term(admin: SchoolAdmin, term_id: UUID, body: DatesUpdate, db: Db, trail: CurrentTrail) -> OneTerm:
    return calendar.update_term(db, admin, term_id, body, trail)


@router.post("/terms/{term_id}/open", response_model=OneTerm, dependencies=[audited("term.open")])
def open_term(admin: SchoolAdmin, term_id: UUID, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return calendar.change_term(db, admin, term_id, service.open_term, once, trail)


@router.get("/terms/{term_id}/closing-check")
def closing_check(admin: SchoolAdmin, term_id: UUID, db: Db) -> DataResponse[ClosingCheck]:
    return calendar.closing_check(db, admin, term_id)


@router.post("/terms/{term_id}/close", response_model=OneTerm, dependencies=[audited("term.close")])
def close_term(admin: SchoolAdmin, term_id: UUID, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return calendar.change_term(db, admin, term_id, service.close_term, once, trail)


@router.delete("/terms/{term_id}", status_code=204, dependencies=[audited("term.delete")])
def delete_term(admin: SchoolAdmin, term_id: UUID, db: Db, trail: CurrentTrail) -> Response:
    return calendar.delete_term(db, admin, term_id, trail)


@router.get("/terms/{term_id}/teaching")
def teaching(admin: SchoolAdmin, term_id: UUID, db: Db) -> DataResponse[list[ClassTeaching]]:
    return calendar.teaching(db, admin, term_id)

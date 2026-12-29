"""Contract §10.21, without `GET /terms/{term_id}/teaching`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import preparation
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.permissions import SchoolAdmin
from app.schemas.common import DataResponse
from app.schemas.preparation import (
    OfClass,
    OutcomesUpdate,
    Preparation,
    PreparedStudent,
    PreparedTeaching,
    TeachingPlan,
)

router = APIRouter(prefix="/academic-years/{year_id}/preparation", tags=["Preparing a new year"])


@router.get("")
def show(admin: SchoolAdmin, year_id: UUID, db: Db) -> DataResponse[Preparation]:
    return preparation.show(db, admin, year_id)


@router.get("/students")
def students(
    admin: SchoolAdmin, year_id: UUID, db: Db, query: Annotated[OfClass, Query()]
) -> DataResponse[list[PreparedStudent]]:
    return preparation.students(db, admin, year_id, query.class_id)


@router.put("/students", status_code=204, dependencies=[audited("academic_year.prepare_students")])
def save_students(admin: SchoolAdmin, year_id: UUID, body: OutcomesUpdate, db: Db, trail: CurrentTrail) -> Response:
    return preparation.save_students(db, admin, year_id, body, trail)


@router.get("/teaching")
def teaching(
    admin: SchoolAdmin, year_id: UUID, db: Db, query: Annotated[OfClass, Query()]
) -> DataResponse[PreparedTeaching]:
    return preparation.teaching(db, admin, year_id, query.class_id)


@router.put("/teaching", status_code=204, dependencies=[audited("academic_year.prepare_teaching")])
def save_teaching(admin: SchoolAdmin, year_id: UUID, body: TeachingPlan, db: Db, trail: CurrentTrail) -> Response:
    return preparation.save_teaching(db, admin, year_id, body, trail)

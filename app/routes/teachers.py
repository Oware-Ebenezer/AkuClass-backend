"""Contract §10.3."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import teachers
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import SchoolAdmin
from app.schemas.accounts import AccountData, AccountStatusUpdate
from app.schemas.common import DataResponse, PageResponse
from app.schemas.people import (
    TeacherCreate,
    TeacherDetail,
    TeacherFilter,
    TeacherItem,
    TeacherQuery,
    TeacherUpdate,
    TeacherWithAccount,
)

router = APIRouter(tags=["Teachers"])


class TeacherExport(TeacherFilter):
    format: Literal["csv"] = "csv"


@router.get("/teachers")
def index(admin: SchoolAdmin, db: Db, query: Annotated[TeacherQuery, Query()]) -> PageResponse[TeacherItem]:
    return teachers.index(db, admin, query)


@router.post(
    "/teachers",
    status_code=201,
    response_model=DataResponse[TeacherWithAccount],
    dependencies=[audited("teacher.create")],
)
def create(admin: SchoolAdmin, body: TeacherCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return teachers.create(db, admin, body, once, trail)


@router.get("/teachers/export", response_class=Response, dependencies=[audited("teacher.export")])
def export(admin: SchoolAdmin, db: Db, query: Annotated[TeacherExport, Query()], trail: CurrentTrail) -> Response:
    return teachers.export(db, admin, query, trail)


@router.get("/teachers/{teacher_id}")
def show(admin: SchoolAdmin, teacher_id: UUID, db: Db) -> DataResponse[TeacherDetail]:
    return teachers.show(db, admin, teacher_id)


@router.patch("/teachers/{teacher_id}", dependencies=[audited("teacher.update")])
def update(
    admin: SchoolAdmin, teacher_id: UUID, body: TeacherUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[TeacherDetail]:
    return teachers.update(db, admin, teacher_id, body, trail)


@router.patch("/teachers/{teacher_id}/status", dependencies=[audited("teacher.update_status")])
def set_status(
    admin: SchoolAdmin, teacher_id: UUID, body: AccountStatusUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[TeacherDetail]:
    return teachers.set_status(db, admin, teacher_id, body.status, trail)


@router.post("/teachers/{teacher_id}/reset-password", dependencies=[audited("teacher.reset_password")])
def reset_password(admin: SchoolAdmin, teacher_id: UUID, db: Db, trail: CurrentTrail) -> DataResponse[AccountData]:
    return teachers.reset_password(db, admin, teacher_id, trail)

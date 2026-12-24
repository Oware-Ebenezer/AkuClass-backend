"""Contract §10.18. Only for a Super Admin."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import schools
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import SuperAdmin
from app.schemas.common import DataResponse, PageResponse
from app.schemas.schools import SchoolCreate, SchoolDetail, SchoolItem, SchoolQuery, SchoolStatusUpdate, SchoolUpdate

router = APIRouter(prefix="/schools", tags=["Schools"])


@router.get("")
def index(_: SuperAdmin, db: Db, query: Annotated[SchoolQuery, Query()]) -> PageResponse[SchoolItem]:
    return schools.index(db, query)


@router.post("", status_code=201, response_model=DataResponse[SchoolDetail], dependencies=[audited("school.create")])
def create(_: SuperAdmin, body: SchoolCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return schools.create(db, body, once, trail)


@router.get("/{school_id}")
def show(_: SuperAdmin, school_id: UUID, db: Db) -> DataResponse[SchoolDetail]:
    return schools.show(db, school_id)


@router.patch("/{school_id}", dependencies=[audited("school.update")])
def update(
    _: SuperAdmin, school_id: UUID, body: SchoolUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[SchoolDetail]:
    return schools.update(db, school_id, body, trail)


@router.patch("/{school_id}/status", dependencies=[audited("school.update_status")])
def set_status(
    _: SuperAdmin, school_id: UUID, body: SchoolStatusUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[SchoolDetail]:
    return schools.set_status(db, school_id, body.status, trail)

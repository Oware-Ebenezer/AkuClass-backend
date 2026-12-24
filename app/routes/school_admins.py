"""Contract §10.19. Only for a Super Admin."""

from uuid import UUID

from fastapi import APIRouter, Response

from app.controllers import school_admins
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import SuperAdmin
from app.schemas.accounts import AccountData, AccountStatusUpdate
from app.schemas.common import DataResponse
from app.schemas.schools import AdminCreate, AdminData, AdminUpdate, AdminWithAccount

router = APIRouter(tags=["School admins"])


@router.get("/schools/{school_id}/admins")
def index(_: SuperAdmin, school_id: UUID, db: Db) -> DataResponse[list[AdminData]]:
    return school_admins.index(db, school_id)


@router.post(
    "/schools/{school_id}/admins",
    status_code=201,
    response_model=DataResponse[AdminWithAccount],
    dependencies=[audited("school_admin.create")],
)
def create(_: SuperAdmin, school_id: UUID, body: AdminCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return school_admins.create(db, school_id, body, once, trail)


@router.patch("/school-admins/{user_id}", dependencies=[audited("school_admin.update")])
def update(_: SuperAdmin, user_id: UUID, body: AdminUpdate, db: Db, trail: CurrentTrail) -> DataResponse[AdminData]:
    return school_admins.update(db, user_id, body, trail)


@router.patch("/school-admins/{user_id}/status", dependencies=[audited("school_admin.update_status")])
def set_status(
    _: SuperAdmin, user_id: UUID, body: AccountStatusUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[AdminData]:
    return school_admins.set_status(db, user_id, body.status, trail)


@router.post("/school-admins/{user_id}/reset-password", dependencies=[audited("school_admin.reset_password")])
def reset_password(_: SuperAdmin, user_id: UUID, db: Db, trail: CurrentTrail) -> DataResponse[AccountData]:
    return school_admins.reset_password(db, user_id, trail)

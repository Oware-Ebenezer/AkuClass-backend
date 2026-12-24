"""Contract §10.12 (Super Admin) and §10.20."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.controllers import platform
from app.core.database import Db
from app.core.permissions import SuperAdmin
from app.schemas.common import DataResponse, PageResponse
from app.schemas.platform import AuditEntry, AuditQuery, PlatformDashboard

router = APIRouter(tags=["Platform"])


@router.get("/dashboard/super-admin")
def dashboard(_: SuperAdmin, db: Db) -> DataResponse[PlatformDashboard]:
    return platform.dashboard(db)


@router.get("/audit-logs")
def audit_log(_: SuperAdmin, db: Db, query: Annotated[AuditQuery, Query()]) -> PageResponse[AuditEntry]:
    return platform.audit_log(db, query)

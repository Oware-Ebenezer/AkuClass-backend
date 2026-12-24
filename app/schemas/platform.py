"""Contract §10.12 (Super Admin) and §10.20."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import AuditOutcome, Role
from app.schemas.common import Named, PageQuery, Text


class SchoolTotals(BaseModel):
    total: int
    active: int
    suspended: int


class Attention(BaseModel):
    school: Named
    reasons: list[Literal["NO_ACTIVE_ADMIN", "NO_ACTIVE_YEAR", "NO_COMBINED_ADMIN"]]


class PlatformDashboard(BaseModel):
    schools: SchoolTotals
    students: int
    teachers: int
    school_admins: int
    attention: list[Attention]


class AuditQuery(PageQuery):
    school_id: UUID | None = None
    actor_user_id: UUID | None = None
    action: Text | None = None
    outcome: AuditOutcome | None = None
    request_id: Text | None = None  # typed by hand, so anything that is no reference simply finds nothing
    from_: date | None = Field(None, alias="from")
    to: date | None = None


class Actor(BaseModel):
    id: UUID
    display_name: str
    role: Role


class AuditEntry(BaseModel):
    id: UUID
    created_at: datetime
    school: Named | None
    actor: Actor | None
    action: str
    entity_type: str
    entity_id: UUID | None
    outcome: AuditOutcome
    error_code: str | None
    fields: list[str]
    request_id: UUID | None  # null for a command on the server
    ip_address: str | None

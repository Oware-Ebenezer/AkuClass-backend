from sqlalchemy.orm import Session

from app.models import AuditLog, Role, School, User
from app.repositories import audit_logs
from app.schemas.common import DataResponse, Named, PageResponse
from app.schemas.platform import Actor, AuditEntry, AuditQuery, PlatformDashboard
from app.services import platform


def dashboard(db: Session) -> DataResponse[PlatformDashboard]:
    return DataResponse(data=platform.dashboard(db))


def _entry(entry: AuditLog, school: School | None, actor: User | None) -> AuditEntry:
    # §7.1: a Super Admin never learns who a school's students are, so a student's own sign-in shows no name.
    return AuditEntry(
        id=entry.id,
        created_at=entry.created_at,
        school=school and Named.model_validate(school),
        actor=actor
        and Actor(
            id=actor.id,
            display_name="A student" if actor.role == Role.STUDENT else actor.display_name,
            role=actor.role,
        ),
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        outcome=entry.outcome,
        error_code=entry.error_code,
        fields=entry.details.get("fields", []),
        request_id=entry.request_id,
        ip_address=entry.ip_address,
    )


def audit_log(db: Session, query: AuditQuery) -> PageResponse[AuditEntry]:
    rows, total = audit_logs.search(db, query)
    return PageResponse(data=[_entry(*row) for row in rows], pagination=query.pagination(total))

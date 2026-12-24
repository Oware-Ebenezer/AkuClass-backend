"""The audit log (contract §9.23).

Every route that changes something names its action: `dependencies=[audited("student.create")]`. The service calls
`trail.success(...)`, which is saved together with the change. Refusals and failures are recorded from the error itself.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.database import open_session
from app.models import AuditLog, AuditOutcome, User

log = logging.getLogger("akuclass")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")


@dataclass
class Trail:
    action: str
    fields: list[str] = field(default_factory=list)
    request_id: UUID | None = None
    ip_address: str | None = None
    actor_user_id: UUID | None = None
    school_id: UUID | None = None
    entity_id: UUID | None = None

    def about(self, user: User) -> None:
        """For actions on a user account."""
        self.entity_id, self.school_id = user.id, user.school_id

    def success(self, db: Session) -> None:
        self.add(db, AuditOutcome.SUCCESS)

    def add(self, db: Session, outcome: AuditOutcome, error_code: str | None = None) -> None:
        db.add(
            AuditLog(
                school_id=self.school_id,
                actor_user_id=self.actor_user_id,
                action=self.action,
                entity_type=self.action.split(".")[0],
                entity_id=self.entity_id,
                outcome=outcome,
                error_code=error_code,
                request_id=self.request_id,
                ip_address=self.ip_address,
                details={"fields": self.fields} if self.fields else {},
            )
        )

    def record_problem(self, engine: Engine, outcome: AuditOutcome, error_code: str) -> None:
        """In its own transaction: the one of the refused change has been undone."""
        try:
            with open_session(engine) as db:
                self.add(db, outcome, error_code)
                db.commit()
        except Exception:
            log.exception("Could not write to the audit log: %s %s %s", self.action, outcome, self.request_id)


def audited(action: str) -> Any:
    async def start(request: Request) -> None:
        # Names of the fields that were sent, never their values. Anything that is not shaped like a name is left out.
        names: list[str] = []
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                body = await request.json()
            except ValueError, RecursionError:
                body = None
            if isinstance(body, dict):
                names = [k for k in body if _FIELD_NAME.fullmatch(k)][:40]
        request.state.trail = Trail(
            action=action,
            fields=names,
            request_id=UUID(request.state.request_id),
            ip_address=client_address(request),
        )

    start.audit_action = action
    return Depends(start)


def client_address(request: Request) -> str:
    return (request.client.host if request.client else "unknown")[:45]


def get_trail(request: Request) -> Trail:
    return request.state.trail


CurrentTrail = Annotated[Trail, Depends(get_trail)]

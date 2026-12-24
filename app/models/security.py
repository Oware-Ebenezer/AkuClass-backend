"""Tables behind sign-in, the audit log and repeated requests. Only the audit log is ever returned by the API."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Created, choice


class RefreshSession(Created, Base):
    """Contract §9.28. One row per token; all tokens of one sign-in share a session_id."""

    __tablename__ = "refresh_sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    session_expires_at: Mapped[datetime]
    replaced_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class SignInAttempt(Created, Base):
    """Failed sign-ins of the last minutes (§6.3). Holds no login name: people type passwords there by mistake."""

    __tablename__ = "sign_in_attempts"
    __table_args__ = (Index(None, "login_hash", "created_at"), Index(None, "ip_address", "created_at"))

    login_hash: Mapped[str] = mapped_column(String(64))
    ip_address: Mapped[str] = mapped_column(String(45))


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    REFUSED = "REFUSED"
    FAILED = "FAILED"


class AuditLog(Created, Base):
    """Contract §9.23."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index(None, "created_at"), Index(None, "school_id", "created_at"))

    school_id: Mapped[UUID | None] = mapped_column(ForeignKey("schools.id"))
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[UUID | None]
    outcome: Mapped[AuditOutcome] = mapped_column(choice(AuditOutcome, "outcome"))
    error_code: Mapped[str | None] = mapped_column(String(60))
    request_id: Mapped[UUID | None] = mapped_column(index=True)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    details: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class IdempotencyKey(Created, Base):
    """Contract §9.30."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(500))
    body_hash: Mapped[str] = mapped_column(String(64))
    response_status: Mapped[int]
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(index=True)

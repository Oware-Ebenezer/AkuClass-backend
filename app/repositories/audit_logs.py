from datetime import UTC, datetime, time
from uuid import UUID

from sqlalchemy import false, func, select
from sqlalchemy.orm import Session, lazyload

from app.models import AuditLog, School, User
from app.schemas.platform import AuditQuery


def search(db: Session, q: AuditQuery) -> tuple[list[tuple[AuditLog, School | None, User | None]], int]:
    conditions = []
    for column, value in (
        (AuditLog.school_id, q.school_id),
        (AuditLog.actor_user_id, q.actor_user_id),
        (AuditLog.action, q.action),
        (AuditLog.outcome, q.outcome),
    ):
        if value:
            conditions.append(column == value)
    if q.request_id:
        try:
            conditions.append(AuditLog.request_id == UUID(q.request_id.strip()))
        except ValueError:
            conditions.append(false())
    # Days in UTC, which is also the time in Ghana.
    if q.from_:
        conditions.append(AuditLog.created_at >= datetime.combine(q.from_, time.min, UTC))
    if q.to:
        conditions.append(AuditLog.created_at <= datetime.combine(q.to, time.max, UTC))

    total = db.scalar(select(func.count(AuditLog.id)).where(*conditions))
    page = (
        select(AuditLog, School, User)
        .outerjoin(School, School.id == AuditLog.school_id)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .options(lazyload(User.school))
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .offset(q.offset)
        .limit(q.page_size)
    )
    return [tuple(row) for row in db.execute(page)], total

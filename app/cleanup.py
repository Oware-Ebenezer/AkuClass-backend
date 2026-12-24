"""Deletes what may no longer be kept: python -m app.cleanup

On a real server, run it once a day. Running it more often does no harm.
"""

from sqlalchemy import delete, func, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import make_engine, open_session
from app.models import AuditLog, IdempotencyKey, RefreshSession, SignInAttempt


def clean(db: Session) -> dict[str, int]:
    old = {
        AuditLog: AuditLog.created_at < func.now() - text("interval '24 months'"),  # contract §9.23
        IdempotencyKey: IdempotencyKey.expires_at < func.now(),  # §9.30
        RefreshSession: RefreshSession.session_expires_at < func.now(),
        SignInAttempt: SignInAttempt.created_at < func.now() - text("interval '1 day'"),
    }
    counts = {model.__tablename__: db.execute(delete(model).where(rule)).rowcount for model, rule in old.items()}
    db.commit()
    return counts


if __name__ == "__main__":
    with open_session(make_engine(Settings().database_url)) as db:
        for table, count in clean(db).items():
            print(f"{table}: {count} deleted")

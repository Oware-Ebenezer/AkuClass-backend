"""The same request sent twice is saved once (contract §3.6)."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import Db
from app.core.errors import ApiError
from app.core.permissions import SignedIn
from app.models import IdempotencyKey

KEPT_FOR = timedelta(hours=24)


@dataclass
class Once:
    db: Session
    user_id: UUID
    key: str
    method: str
    path: str
    body_hash: str

    def run(
        self,
        change: Callable[[], BaseModel],
        status: int = 201,
        finish: Callable[[dict[str, Any], bool], BaseModel] | None = None,
    ) -> JSONResponse:
        """Runs `change` and commits it together with its answer, or returns the answer of the first time.

        The answer of `change` is stored, so it must not hold a password. For the accounts of §6.9, `finish` turns the
        stored answer into the one that is sent, with a new temporary password. It runs every time, and is told
        whether this is a repeat.
        """
        # Held until the commit. A second request finds it taken instead of waiting.
        lock = func.pg_try_advisory_xact_lock(func.hashtextextended(f"{self.user_id}:{self.key}", 2))
        if not self.db.scalar(select(lock)):
            raise ApiError(409, "REQUEST_IN_PROGRESS", "This is already being saved. Please wait a moment.")

        now = datetime.now(UTC)
        mine = (IdempotencyKey.user_id == self.user_id, IdempotencyKey.key == self.key)
        earlier = self.db.scalar(select(IdempotencyKey).where(*mine))
        if earlier and earlier.expires_at <= now:
            self.db.delete(earlier)
            self.db.flush()
        elif earlier:
            if (earlier.method, earlier.path, earlier.body_hash) != (self.method, self.path, self.body_hash):
                message = "This request was already sent with different information."
                raise ApiError(422, "IDEMPOTENCY_KEY_REUSED", message)
            body = earlier.response_body
            if finish:
                body = finish(body, True).model_dump(mode="json", by_alias=True)
                self.db.commit()
            return JSONResponse(body, earlier.response_status)

        body = change().model_dump(mode="json", by_alias=True)
        self.db.add(
            IdempotencyKey(
                user_id=self.user_id,
                key=self.key,
                method=self.method,
                path=self.path,
                body_hash=self.body_hash,
                response_status=status,
                response_body=body,
                expires_at=now + KEPT_FOR,
            )
        )
        if finish:
            body = finish(body, False).model_dump(mode="json", by_alias=True)
        self.db.commit()
        return JSONResponse(body, status)


async def _once(
    request: Request, db: Db, user: SignedIn, idempotency_key: Annotated[str | None, Header()] = None
) -> Once:
    if not idempotency_key or len(idempotency_key) > 200:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "The Idempotency-Key header is missing or too long.")
    body_hash = hashlib.sha256(await request.body()).hexdigest()
    return Once(db, user.id, idempotency_key, request.method, request.url.path, body_hash)


SaveOnce = Annotated[Once, Depends(_once)]

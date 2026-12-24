"""For monitoring, not used by the web or mobile app."""

import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import Db
from app.core.errors import ApiError
from app.schemas.common import DataResponse, ErrorResponse

router = APIRouter(tags=["Health"])
log = logging.getLogger("akuclass")


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health", responses={503: {"model": ErrorResponse}})
def health(db: Db) -> DataResponse[Health]:
    """Says whether the API is running and can reach its database."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as e:
        log.error("Database check failed: %s", e)
        raise ApiError(503, "DATABASE_UNAVAILABLE", "The database cannot be reached.") from e
    return DataResponse(data=Health())

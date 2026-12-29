"""Start with: python -m uvicorn --factory app.main:create_app --reload"""

import logging

from fastapi import APIRouter, FastAPI
from starlette.middleware.cors import CORSMiddleware

from app.core.config import Settings
from app.core.database import make_engine
from app.core.errors import install_error_handlers
from app.core.middleware import RequestReference, UnexpectedErrors
from app.routes import (
    auth,
    calendar,
    classes,
    health,
    platform,
    preparation,
    school_admins,
    schools,
    students,
    teachers,
)
from app.schemas.common import ErrorResponse


def configure_logging() -> None:
    logger = logging.getLogger("akuclass")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    # Uvicorn's own request log prints query strings, which can hold names.
    logging.getLogger("uvicorn.access").disabled = True


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging()
    docs = settings.environment == "development"
    app = FastAPI(
        title="AkuClass API",
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)  # connects at the first request
    install_error_handlers(app)

    # The last one added is the outermost.
    app.add_middleware(UnexpectedErrors)
    app.add_middleware(
        CORSMiddleware,  # contract §6.10
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["Retry-After", "X-Request-ID"],
    )
    app.add_middleware(RequestReference)

    # Shows our own error envelope in the documentation instead of FastAPI's.
    api = APIRouter(prefix="/api/v1", responses={422: {"model": ErrorResponse}})
    api.include_router(health.router)
    for module in (auth, schools, school_admins, platform, calendar, preparation, classes, students, teachers):
        api.include_router(module.router)
    app.include_router(api)
    return app

"""Contract §10.1. The two password-link endpoints wait for an email service (backlog D4)."""

from fastapi import APIRouter, Depends, Request, Response

from app.controllers import auth
from app.core.audit import CurrentTrail, audited
from app.core.config import CurrentSettings
from app.core.database import Db
from app.core.errors import ApiError
from app.core.permissions import AnySignedIn
from app.schemas.auth import ChangePasswordRequest, CurrentUserData, LoginRequest, TokenData
from app.schemas.common import DataResponse, ErrorResponse

router = APIRouter(prefix="/auth", tags=["Sign-in"], responses={401: {"model": ErrorResponse}})


def _from_web_app(request: Request, settings: CurrentSettings) -> None:
    """These two rely on the cookie, so another website must not be able to call them (§6.10)."""
    if request.headers.get("origin") not in settings.allowed_origins:
        raise ApiError(403, "FORBIDDEN", "This request did not come from AkuClass.")


@router.post("/login", response_model=DataResponse[TokenData], dependencies=[audited("auth.login")])
def login(request: Request, body: LoginRequest, db: Db, settings: CurrentSettings, trail: CurrentTrail) -> Response:
    return auth.login(request, body, db, settings, trail)


@router.post("/refresh", response_model=DataResponse[TokenData], dependencies=[Depends(_from_web_app)])
def refresh(request: Request, db: Db, settings: CurrentSettings) -> Response:
    return auth.refresh(request, db, settings)


@router.post("/logout", status_code=204, dependencies=[Depends(_from_web_app)])
def logout(request: Request, db: Db) -> Response:
    return auth.logout(request, db)


@router.get("/me")
def me(identity: AnySignedIn, db: Db) -> DataResponse[CurrentUserData]:
    return auth.me(db, identity)


@router.post("/change-password", status_code=204, dependencies=[audited("auth.change_password")])
def change_password(identity: AnySignedIn, body: ChangePasswordRequest, db: Db, trail: CurrentTrail) -> Response:
    return auth.change_password(identity, body, db, trail)

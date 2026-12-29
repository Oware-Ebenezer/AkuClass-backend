from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail, client_address
from app.core.config import Settings
from app.core.permissions import Identity
from app.core.security import ACCESS_TOKEN_LIFETIME
from app.models import PeriodStatus, Role, User
from app.repositories import calendar, people
from app.schemas.auth import (
    AcademicContext,
    ActiveTerm,
    ChangePasswordRequest,
    CurrentUserData,
    LoginRequest,
    SchoolSummary,
    TokenData,
)
from app.schemas.common import DataResponse, Named
from app.services import access, auth

COOKIE = "akuclass_refresh"
# Browsers accept a Secure cookie from http://localhost, so development needs no exception.
_COOKIE = {"path": "/api/v1/auth", "secure": True, "httponly": True, "samesite": "strict"}


def _answer(tokens: auth.SignedInTokens) -> JSONResponse:
    data = TokenData(access_token=tokens.access_token, expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()))
    answer = JSONResponse(DataResponse(data=data).model_dump())
    answer.set_cookie(COOKIE, tokens.refresh_token, max_age=tokens.refresh_seconds, **_COOKIE)
    return answer


def login(request: Request, body: LoginRequest, db: Session, settings: Settings, trail: Trail) -> JSONResponse:
    key = settings.jwt_secret.get_secret_value()
    tokens = auth.sign_in(db, body.login, body.password, client_address(request), key, trail)
    db.commit()
    return _answer(tokens)


def refresh(request: Request, db: Session, settings: Settings) -> JSONResponse:
    tokens = auth.refresh(db, request.cookies.get(COOKIE), settings.jwt_secret.get_secret_value())
    db.commit()
    return _answer(tokens)


def logout(request: Request, db: Session) -> Response:
    auth.sign_out(db, request.cookies.get(COOKIE))
    db.commit()
    answer = Response(status_code=204)
    answer.delete_cookie(COOKIE, **_COOKIE)
    return answer


def _context(db: Session, user: User) -> AcademicContext | None:
    """§6.5. With the active term of each division the user manages, teaches in or learns in."""
    if user.role == Role.SUPER_ADMIN:
        return None
    year = calendar.active(db, user.school_id)
    mine = [t for t in year.terms if t.status == PeriodStatus.ACTIVE] if year else []
    divisions = access.readable_divisions(db, user)
    if user.role == Role.STUDENT and year and (student := people.student_of(db, user.id)):
        here = people.latest(db, [student.id], year).values()
        divisions = {e.school_class.division for e in here}
    return AcademicContext(
        academic_year=year and Named.model_validate(year),
        terms=[ActiveTerm.model_validate(t) for t in mine if t.division in divisions],
    )


def me(db: Session, identity: Identity) -> DataResponse[CurrentUserData]:
    user, school = identity.user, identity.user.school
    return DataResponse(
        data=CurrentUserData(
            id=user.id,
            display_name=user.display_name,
            role=user.role,
            status=user.status,
            must_change_password=user.must_change_password,
            administrative_scope=user.administrative_scope,
            school=school
            and SchoolSummary(
                id=school.id, name=school.name, code=school.code, school_type=school.school_type, logo_url=None
            ),
            academic_context=_context(db, user),
        )
    )


def change_password(identity: Identity, body: ChangePasswordRequest, db: Session, trail: Trail) -> Response:
    auth.change_password(db, identity.user, identity.session_id, body.current_password, body.new_password, trail)
    db.commit()
    return Response(status_code=204)

"""Who is asking, and what they may touch (contract §6.4, §7, §8.3).

Nothing in the token is trusted beyond the user's identity: role, school, scope and status are read on every request.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import CurrentSettings
from app.core.database import Db
from app.core.errors import ApiError, field_problem
from app.core.security import TokenExpired, TokenInvalid, read_access_token
from app.models import Division, Role, SchoolType, Scope, User
from app.repositories import sessions

_bearer = HTTPBearer(auto_error=False, description="The access_token of POST /auth/login")


@dataclass(frozen=True)
class Identity:
    user: User
    session_id: UUID


def _unauthenticated() -> ApiError:
    return ApiError(401, "UNAUTHENTICATED", "Please sign in.")


def any_signed_in(
    request: Request,
    db: Db,
    settings: CurrentSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Identity:
    """Also accepts someone who must still change a temporary password. Only for the endpoints §6.9 names."""
    if credentials is None:
        raise _unauthenticated()
    try:
        token = read_access_token(credentials.credentials, settings.jwt_secret.get_secret_value())
    except TokenExpired as e:
        raise ApiError(401, "TOKEN_EXPIRED", "Your sign-in needs to be renewed.") from e
    except TokenInvalid as e:
        raise _unauthenticated() from e
    user = db.get(User, token.user_id)
    if user is None or not user.may_sign_in or not sessions.is_live(db, user.id, token.session_id, datetime.now(UTC)):
        raise _unauthenticated()
    if trail := getattr(request.state, "trail", None):
        trail.actor_user_id, trail.school_id = user.id, user.school_id
    return Identity(user, token.session_id)


AnySignedIn = Annotated[Identity, Depends(any_signed_in)]


def signed_in(identity: AnySignedIn) -> User:
    if identity.user.must_change_password:
        raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "Choose a new password first.")
    return identity.user


SignedIn = Annotated[User, Depends(signed_in)]


def _allow(*roles: Role):
    def check(user: SignedIn) -> User:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN", "You do not have permission to do this.")
        return user

    return Depends(check)


SuperAdmin = Annotated[User, _allow(Role.SUPER_ADMIN)]
SchoolAdmin = Annotated[User, _allow(Role.SCHOOL_ADMIN)]
OnlyTeacher = Annotated[User, _allow(Role.TEACHER)]
SchoolStaff = Annotated[User, _allow(Role.SCHOOL_ADMIN, Role.TEACHER)]


def school_divisions(school_type: SchoolType) -> frozenset[Division]:
    return frozenset(Division if school_type == SchoolType.JHS_SHS else (Division(school_type.value),))


def managed_divisions(admin: User) -> frozenset[Division]:
    """§8.1: the divisions the school has, limited to the admin's scope."""
    if admin.role != Role.SCHOOL_ADMIN:
        return frozenset()
    divisions = school_divisions(admin.school.school_type)
    return divisions if admin.administrative_scope == Scope.BOTH else divisions & {admin.administrative_scope.value}


def out_of_scope(message: str = "This belongs to a part of the school you do not manage.") -> ApiError:
    """For a record the user may see but not change (§7.5)."""
    return ApiError(403, "OUT_OF_SCOPE", message)


def not_found(message: str, *, outside_scope: bool = False) -> ApiError:
    """The same answer for a record that does not exist and one the user may not see. Only the audit log differs."""
    return ApiError(404, "RESOURCE_NOT_FOUND", message, audit=outside_scope)


def need_division(admin: User, division: str) -> None:
    if division not in managed_divisions(admin):
        raise out_of_scope()


def check_division(admin: User, division: str, field: str) -> None:
    """For a form that names a division: 422 if the school does not have it (§8.1), 403 if someone else manages it."""
    if division not in school_divisions(admin.school.school_type):
        raise field_problem(field, "INVALID", "This school does not have that division.")
    need_division(admin, division)


def need_whole_school(admin: User) -> None:
    """For what the whole school shares, such as periods and academic years."""
    if admin.role != Role.SCHOOL_ADMIN or managed_divisions(admin) != school_divisions(admin.school.school_type):
        raise out_of_scope()

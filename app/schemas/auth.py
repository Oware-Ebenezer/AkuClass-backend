"""Contract §6."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import MIN_PASSWORD_LENGTH
from app.models import Division, Role, SchoolType, Scope, UserStatus
from app.schemas.common import Named, Text

# Long enough for any real password, and stops someone sending megabytes to be hashed.
TypedPassword = Annotated[str, Field(min_length=1, max_length=1000)]


class LoginRequest(BaseModel):
    login: Annotated[Text, Field(min_length=1, max_length=254)]
    password: TypedPassword


class TokenData(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class ChangePasswordRequest(BaseModel):
    current_password: TypedPassword
    new_password: Annotated[str, Field(min_length=MIN_PASSWORD_LENGTH, max_length=1000)]


class SchoolSummary(BaseModel):
    id: UUID
    name: str
    code: str
    school_type: SchoolType
    logo_url: str | None


class ActiveTerm(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    division: Division


class AcademicContext(BaseModel):
    academic_year: Named | None
    terms: list[ActiveTerm]


class CurrentUserData(BaseModel):
    id: UUID
    display_name: str
    role: Role
    status: UserStatus
    must_change_password: bool
    administrative_scope: Scope | None
    school: SchoolSummary | None
    academic_context: AcademicContext | None

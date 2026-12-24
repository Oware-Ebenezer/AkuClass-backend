"""Contract §10.18 and §10.19."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models import SchoolStatus, SchoolType, Scope, UserStatus
from app.schemas.accounts import AccountData
from app.schemas.common import Address, Email, Named, OtherNames, PageQuery, PersonName, Phone, Search, TrimmedText


def _code(value: str) -> str:
    value = value.strip().upper()
    if not (value.isascii() and value.isalnum() and 3 <= len(value) <= 10):
        raise ValueError("Use 3 to 10 letters and digits.")
    return value


SchoolName = Annotated[TrimmedText, Field(min_length=1, max_length=150)]
SchoolCode = Annotated[str, AfterValidator(_code)]


class SchoolCreate(BaseModel):
    name: SchoolName
    code: SchoolCode
    school_type: SchoolType
    address: Address = None
    phone: Phone | None = None
    email: Email | None = None


class SchoolUpdate(BaseModel):
    """Only what was sent is changed. The first three may be left out, but not be null."""

    name: SchoolName = None
    code: SchoolCode = None
    school_type: SchoolType = None
    address: Address = None
    phone: Phone | None = None
    email: Email | None = None


class SchoolStatusUpdate(BaseModel):
    status: SchoolStatus


class SchoolQuery(PageQuery):
    search: Search = ""
    status: SchoolStatus | None = None
    school_type: SchoolType | None = None


class SchoolCounts(BaseModel):
    students: int = 0
    teachers: int = 0
    active_admins: int = 0


class SchoolItem(BaseModel):
    id: UUID
    name: str
    code: str
    school_type: SchoolType
    status: SchoolStatus
    counts: SchoolCounts
    created_at: datetime


class SchoolDetail(SchoolItem):
    address: str | None
    phone: str | None
    email: str | None
    active_academic_year: Named | None


class AdminCreate(BaseModel):
    first_name: PersonName
    other_names: OtherNames = None
    last_name: PersonName
    email: Email
    administrative_scope: Scope


class AdminUpdate(BaseModel):
    """Only what was sent is changed. All but `other_names` may be left out, but not be null."""

    first_name: PersonName = None
    other_names: OtherNames = None
    last_name: PersonName = None
    email: Email = None
    administrative_scope: Scope = None


class AdminData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    school_id: UUID
    first_name: str
    other_names: str | None
    last_name: str
    display_name: str
    email: str
    administrative_scope: Scope
    status: UserStatus
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime


class AdminWithAccount(AccountData):
    admin: AdminData

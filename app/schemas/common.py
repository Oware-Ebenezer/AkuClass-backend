"""The response envelopes of contract §4."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


class DataResponse[T](BaseModel):
    success: Literal[True] = True
    data: T


class Named(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class Pagination(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class PageResponse[T](BaseModel):
    success: Literal[True] = True
    data: list[T]
    pagination: Pagination


class PageQuery(BaseModel):
    """What every paginated list accepts (§11)."""

    page: Annotated[int, Field(ge=1, le=1_000_000)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    def pagination(self, total: int) -> Pagination:
        pages = max(1, -(-total // self.page_size))
        return Pagination(page=self.page, page_size=self.page_size, total=total, total_pages=pages)


class FieldError(BaseModel):
    field: str | None
    code: Literal["REQUIRED", "INVALID", "TOO_LONG", "OUT_OF_RANGE", "DUPLICATE", "NOT_FOUND"]
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[FieldError] | None = None


class ErrorResponse(BaseModel):
    success: Literal[False] = False
    error: ErrorBody


# PostgreSQL cannot store the null character. Rules added to these with Field() keep their usual messages.
Text = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]
TrimmedText = Annotated[Text, StringConstraints(strip_whitespace=True)]
Search = Annotated[Text, StringConstraints(strip_whitespace=True, max_length=150)]
PersonName = Annotated[TrimmedText, Field(min_length=1, max_length=80)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+[0-9]{8,15}$")]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s\x00]+@[^@\s\x00]+\.[^@\s\x00]+$"
    ),
]


def blank_is_none(value: str | None) -> str | None:
    return value or None


Address = Annotated[Annotated[TrimmedText, Field(max_length=300)] | None, AfterValidator(blank_is_none)]
OtherNames = Annotated[Annotated[TrimmedText, Field(max_length=80)] | None, AfterValidator(blank_is_none)]

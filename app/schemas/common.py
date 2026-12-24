"""The response envelopes of contract §4."""

from typing import Literal

from pydantic import BaseModel


class DataResponse[T](BaseModel):
    success: Literal[True] = True
    data: T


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

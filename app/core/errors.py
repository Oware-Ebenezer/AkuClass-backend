"""Every error leaves the API in the envelope of contract §4.4 and §4.5."""

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.schemas.common import ErrorBody, ErrorResponse, FieldError


class ApiError(Exception):
    """Raise this for any refusal the user should see. The message is shown as written."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: list[FieldError] | None = None,
        headers: Mapping[str, str] | None = None,
    ):
        super().__init__(message)
        self.status, self.code, self.message, self.details, self.headers = status, code, message, details, headers


def error_response(
    status: int,
    code: str,
    message: str,
    details: list[FieldError] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details))
    content = body.model_dump()
    if details is None:
        del content["error"]["details"]
    return JSONResponse(content, status, dict(headers) if headers else None)


# Errors that FastAPI raises by itself, before any of our code runs.
_BUILT_IN = {
    400: ("BAD_REQUEST", "The request could not be read."),
    401: ("UNAUTHENTICATED", "Please sign in."),
    403: ("FORBIDDEN", "You do not have permission to do this."),
    404: ("RESOURCE_NOT_FOUND", "The requested item was not found."),
    405: ("METHOD_NOT_ALLOWED", "This action is not available here."),
}
_OUT_OF_RANGE = {"greater_than", "greater_than_equal", "less_than", "less_than_equal"}


def _field_error(error: Mapping[str, Any]) -> FieldError:
    kind: str = error["type"]
    # The first part says where the value was sent (body, query, path). The contract's path starts after it.
    path = [] if kind == "json_invalid" else error["loc"][1:]
    field = ".".join(str(p) for p in path) or None
    limits = error.get("ctx", {})
    if kind == "missing" or (kind == "string_too_short" and error.get("input") == ""):
        return FieldError(field=field, code="REQUIRED", message="This is required.")
    if kind in ("string_too_long", "too_long"):
        unit = "characters" if kind == "string_too_long" else "items"
        return FieldError(field=field, code="TOO_LONG", message=f"Use at most {limits['max_length']} {unit}.")
    if kind in _OUT_OF_RANGE:
        message = error["msg"].replace("Input should be", "Must be") + "."
        return FieldError(field=field, code="OUT_OF_RANGE", message=message)
    if kind == "string_too_short":
        return FieldError(field=field, code="INVALID", message=f"Use at least {limits['min_length']} characters.")
    if kind == "value_error":  # raised by our own validators, which write their message for the user
        return FieldError(field=field, code="INVALID", message=str(limits["error"]))
    return FieldError(field=field, code="INVALID", message="This is not valid.")


def validation_response(errors: Sequence[Mapping[str, Any]]) -> JSONResponse:
    details = [_field_error(e) for e in errors]
    return error_response(422, "VALIDATION_ERROR", "The submitted information is invalid.", details)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def _api_error(_: Request, e: ApiError) -> JSONResponse:
        return error_response(e.status, e.code, e.message, e.details, e.headers)

    @app.exception_handler(RequestValidationError)
    def _validation(_: Request, e: RequestValidationError) -> JSONResponse:
        return validation_response(e.errors())

    @app.exception_handler(HTTPException)
    def _built_in(_: Request, e: HTTPException) -> JSONResponse:
        code, message = _BUILT_IN.get(e.status_code, ("REQUEST_FAILED", "The request could not be completed."))
        return error_response(e.status_code, code, message, headers=e.headers)

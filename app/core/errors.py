"""Every error leaves the API in the envelope of contract §4.4 and §4.5."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException

from app.models import AuditOutcome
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
        audit: bool = False,
    ):
        super().__init__(message)
        self.status, self.code, self.message, self.details, self.headers = status, code, message, details, headers
        # §9.23: 403 and 409 are always recorded, others only when asked, such as a 404 outside the admin's scope.
        self.audit = audit or status in (403, 409)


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
    if kind == "missing" or (kind == "string_too_short" and not str(error.get("input")).strip()):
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


def field_problem(field: str, code: str, message: str) -> ApiError:
    """A 422 that marks one field of the form."""
    return ApiError(422, "VALIDATION_ERROR", message, [FieldError(field=field, code=code, message=message)])


def conflict(message: str, field: str | None = None, code: str = "INVALID") -> ApiError:
    """A 409, which also marks a field of the form if one is given."""
    details = [FieldError(field=field, code=code, message=message)] if field else None
    return ApiError(409, "CONFLICT", message, details)


@contextmanager
def refuse_duplicate(db: Session, constraint: str, field: str, message: str) -> Iterator[None]:
    """Saves what was changed inside. The database decides, so two requests at the same moment cannot both succeed."""
    try:
        yield
        db.flush()
    except IntegrityError as e:
        if e.orig.diag.constraint_name != constraint:
            raise
        raise conflict(message, field, "DUPLICATE") from e


def validation_response(errors: Sequence[Mapping[str, Any]]) -> JSONResponse:
    details = [_field_error(e) for e in errors]
    return error_response(422, "VALIDATION_ERROR", "The submitted information is invalid.", details)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def _api_error(request: Request, e: ApiError) -> JSONResponse:
        answer = error_response(e.status, e.code, e.message, e.details, e.headers)
        trail = getattr(request.state, "trail", None)
        if trail and e.audit:  # after the answer, so its time does not show that an account exists
            answer.background = BackgroundTask(
                trail.record_problem, request.app.state.engine, AuditOutcome.REFUSED, e.code
            )
        return answer

    @app.exception_handler(RequestValidationError)
    def _validation(_: Request, e: RequestValidationError) -> JSONResponse:
        if any(error["loc"][:1] == ("path",) for error in e.errors()):  # an address with something that is no id
            return error_response(404, *_BUILT_IN[404])
        return validation_response(e.errors())

    @app.exception_handler(HTTPException)
    def _built_in(_: Request, e: HTTPException) -> JSONResponse:
        code, message = _BUILT_IN.get(e.status_code, ("REQUEST_FAILED", "The request could not be completed."))
        return error_response(e.status_code, code, message, headers=e.headers)

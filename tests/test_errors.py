from typing import Annotated
from uuid import UUID

import pytest
from pydantic import BaseModel, Field, field_validator

from app.core.errors import ApiError
from app.schemas.common import FieldError
from tests.conftest import WEB


class Enrollment(BaseModel):
    class_id: UUID


class Form(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=5)]
    score: Annotated[int, Field(ge=0, le=50)] = 0
    code: str = "ok"
    enrollment: Enrollment

    @field_validator("code")
    @classmethod
    def check_code(cls, value):
        if value != "ok":
            raise ValueError("Enter a known code.")
        return value


CLASS = {"class_id": "6f0f3b52-3b5c-4f6e-9d3e-0a4a4f4d2a11"}


@pytest.fixture(autouse=True)
def sample_routes(app):
    @app.post("/form")
    def form(body: Form):
        return {}

    @app.get("/broken")
    def broken():
        raise RuntimeError("secret detail")

    @app.get("/conflict")
    def conflict():
        used = FieldError(field="admission_number", code="DUPLICATE", message="Already used.")
        raise ApiError(409, "CONFLICT", "Already used.", [used])

    @app.get("/busy")
    def busy():
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Wait.", headers={"Retry-After": "30"})


@pytest.mark.parametrize(
    ("change", "field", "code", "message"),
    [
        ({"name": None}, "name", "INVALID", "This is not valid."),
        ({"name": ""}, "name", "REQUIRED", "This is required."),
        ({"name": "too long"}, "name", "TOO_LONG", "Use at most 5 characters."),
        ({"score": 51}, "score", "OUT_OF_RANGE", "Must be less than or equal to 50."),
        ({"code": "x"}, "code", "INVALID", "Enter a known code."),
        ({"enrollment": {}}, "enrollment.class_id", "REQUIRED", "This is required."),
        ({"enrollment": {"class_id": "x"}}, "enrollment.class_id", "INVALID", "This is not valid."),
    ],
)
def test_validation_error_names_the_field(client, change, field, code, message):
    answer = client.post("/form", json={"name": "Ama", "enrollment": CLASS} | change)
    assert answer.status_code == 422
    assert answer.json() == {
        "success": False,
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "The submitted information is invalid.",
            "details": [{"field": field, "code": code, "message": message}],
        },
    }


@pytest.mark.parametrize("sent", [{"content": "{not json", "headers": {"Content-Type": "application/json"}}, {}])
def test_unreadable_or_missing_body_belongs_to_no_field(client, sent):
    answer = client.post("/form", **sent)
    assert answer.status_code == 422
    assert [d["field"] for d in answer.json()["error"]["details"]] == [None]


def test_missing_field_is_required(client):
    details = client.post("/form", json={"enrollment": CLASS}).json()["error"]["details"]
    assert [(d["field"], d["code"]) for d in details] == [("name", "REQUIRED")]


def test_conflict_keeps_its_details(client):
    answer = client.get("/conflict")
    assert answer.status_code == 409
    assert answer.json()["error"]["details"][0]["code"] == "DUPLICATE"


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [("GET", "/nowhere", 404, "RESOURCE_NOT_FOUND"), ("GET", "/form", 405, "METHOD_NOT_ALLOWED")],
)
def test_built_in_errors_use_the_envelope(client, method, path, status, code):
    answer = client.request(method, path)
    assert (answer.status_code, answer.json()["error"]["code"]) == (status, code)
    assert "details" not in answer.json()["error"]


def test_unexpected_error_hides_the_cause_but_logs_it(client, caplog):
    answer = client.get("/broken", headers={"Origin": WEB})
    assert answer.status_code == 500
    assert answer.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret detail" not in answer.text
    # The web app can read it, and its reference finds the cause in the log.
    assert answer.headers["Access-Control-Allow-Origin"] == WEB
    reference = answer.headers["X-Request-ID"]
    assert any(reference in r.getMessage() and r.exc_info for r in caplog.records)


def test_headers_of_an_error_are_sent(client):
    assert client.get("/busy").headers["Retry-After"] == "30"

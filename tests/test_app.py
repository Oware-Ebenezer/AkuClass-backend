from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import URL
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import get_db, make_engine
from app.main import create_app
from tests.conftest import WEB


def preflight(client, origin):
    asks = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "idempotency-key,authorization"}
    return client.options("/api/v1/health", headers={"Origin": origin, **asks})


def test_each_answer_has_its_own_reference(client):
    sent = {"X-Request-ID": "chosen-by-caller"}
    ids = [client.get("/nowhere", headers=sent).headers["X-Request-ID"] for _ in range(2)]
    ids.append(preflight(client, WEB).headers["X-Request-ID"])
    assert len({UUID(i) for i in ids}) == 3


def test_log_leaves_out_the_query(client, caplog):
    client.get("/nowhere?search=Akosua")
    assert "/nowhere" in caplog.text
    assert "Akosua" not in caplog.text


def test_only_the_web_app_may_call_from_a_browser(client):
    allowed = preflight(client, WEB)
    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == WEB
    assert allowed.headers["Access-Control-Allow-Credentials"] == "true"
    assert "Access-Control-Allow-Origin" not in preflight(client, "https://elsewhere.example").headers
    exposed = client.get("/nowhere", headers={"Origin": WEB}).headers["Access-Control-Expose-Headers"]
    assert {h.strip() for h in exposed.split(",")} == {"Retry-After", "X-Request-ID"}


@pytest.mark.parametrize("origin", ["*", "https://*.example.com", "https://app.example.com/", "app.example.com"])
def test_inexact_web_addresses_are_refused(origin):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_password="hidden-value", web_origins=origin)


def test_password_stays_out_of_messages():
    settings = Settings(_env_file=None, db_password="p@ss:w/rd%")
    assert settings.database_url.password == "p@ss:w/rd%"
    assert "p@ss" not in f"{settings!r} {settings.database_url}"
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None, db_password="p@ss:w/rd%", db_port="p@ss-in-the-wrong-place")
    assert "p@ss" not in str(e.value)


def test_documentation_is_for_development_only(client, settings):
    schema = client.get("/openapi.json").json()
    assert "HTTPValidationError" not in str(schema)
    live = TestClient(create_app(settings.model_copy(update={"environment": "production"})))
    assert [live.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]


def test_health_reports_a_missing_database(app, client):
    nowhere = make_engine(URL.create("postgresql+psycopg", host="127.0.0.1", port=1, username="x", database="x"))

    def broken_db():
        with Session(nowhere) as session:
            yield session

    app.dependency_overrides[get_db] = broken_db
    answer = client.get("/api/v1/health")
    assert (answer.status_code, answer.json()["error"]["code"]) == (503, "DATABASE_UNAVAILABLE")
    assert "127.0.0.1" not in answer.text

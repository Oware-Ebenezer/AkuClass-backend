"""Tests never touch the development database: they use DB_NAME with _test at the end."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import URL, Engine
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, get_settings
from app.core.database import make_engine
from app.main import create_app

WEB = "http://localhost:5173"


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, db_password="unused", web_origins=WEB)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def _no_database(reason: Exception):
    # REQUIRE_DB=1 turns the skip into a failure, so an automatic check cannot pass without a database.
    if os.environ.get("REQUIRE_DB"):
        raise reason
    pytest.skip("The test database cannot be reached. See 'First time' in README.md.")


@pytest.fixture(scope="session")
def test_database_url() -> URL:
    try:
        url = get_settings().database_url
    except ValidationError as e:  # no .env yet
        _no_database(e)
    return url.set(database=f"{url.database}_test")


@pytest.fixture(scope="session")
def db_engine(test_database_url) -> Iterator[Engine]:
    engine = make_engine(test_database_url)
    try:
        engine.connect().close()
    except OperationalError as e:
        _no_database(e)
    yield engine
    engine.dispose()

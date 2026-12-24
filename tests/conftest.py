"""Tests never touch the development database: they use DB_NAME with _test at the end."""

import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import URL, Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import make_engine, open_session
from app.core.security import hash_password
from app.main import create_app
from app.models import Base, Role, School, SchoolType, Scope, User

WEB = "http://localhost:5173"
KEY = "only-for-tests-only-for-tests-only-for-tests"
PASSWORD = "sample-password"
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, db_password="unused", jwt_secret=KEY, web_origins=WEB)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    return new_client(app)


def new_client(app, address="203.0.113.7") -> TestClient:
    # https, because the refresh cookie is Secure.
    return TestClient(
        app, base_url="https://api.test", raise_server_exceptions=False, client=(address, 5000), headers={"Origin": WEB}
    )


def _no_database(reason: Exception):
    # REQUIRE_DB=1 turns the skip into a failure, so an automatic check cannot pass without a database.
    if os.environ.get("REQUIRE_DB"):
        raise reason
    pytest.skip("The test database cannot be reached. See 'First time' in README.md.")


@pytest.fixture(scope="session")
def test_database_url() -> URL:
    try:
        url = Settings(jwt_secret=KEY).database_url
    except ValidationError as e:  # no .env yet
        _no_database(e)
    return url.set(database=f"{url.database}_test")


@pytest.fixture(scope="session")
def db_engine(test_database_url) -> Iterator[Engine]:
    engine = make_engine(test_database_url)
    try:
        with engine.begin() as c:  # from nothing, so the migrations are tried every time
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
    except OperationalError as e:
        _no_database(e)
    config = Config("alembic.ini")
    config.attributes["url"] = test_database_url
    command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db(app, db_engine) -> Iterator[Session]:
    """An empty database that the app uses too."""
    with db_engine.begin() as c:
        c.execute(text(f"TRUNCATE {', '.join(Base.metadata.tables)}"))
    app.state.engine = db_engine
    with open_session(db_engine) as session:
        yield session


@pytest.fixture
def school(db) -> School:
    school = School(name="Sample School", code="SAMPLE1", school_type=SchoolType.JHS_SHS)
    db.add(school)
    db.commit()
    return school


@pytest.fixture
def admin(db, school) -> User:
    return add_user(db, Role.SCHOOL_ADMIN, school, "ama@example.com", administrative_scope=Scope.BOTH)


def add_user(db, role, school=None, email=None, **more) -> User:
    values = {"first_name": "Ama", "last_name": "Mensah", "password_hash": PASSWORD_HASH, "must_change_password": False}
    user = User(role=role, school_id=school and school.id, email=email, **values | more)
    db.add(user)
    db.commit()
    return user


def sign_in(client, login="ama@example.com", password=PASSWORD):
    """Signs in, and sends the access token with every later request of this client."""
    answer = client.post("/api/v1/auth/login", json={"login": login, "password": password})
    assert answer.status_code == 200, answer.text
    client.headers["Authorization"] = f"Bearer {answer.json()['data']['access_token']}"
    return answer

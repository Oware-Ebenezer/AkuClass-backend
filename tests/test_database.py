"""These need PostgreSQL and are skipped without it."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import Role, SchoolType, Scope
from tests.conftest import add_user


def test_health_reaches_the_database(client, db):
    answer = client.get("/api/v1/health")
    assert (answer.status_code, answer.json()) == (200, {"success": True, "data": {"status": "ok"}})


def test_database_uses_utc_and_utf8(db_engine):
    with db_engine.connect() as c:
        assert c.scalar(text("SHOW timezone")) == "UTC"
        assert c.scalar(text("SHOW server_encoding")) == "UTF8"


def test_migrations_match_the_models_and_can_be_undone(db_engine, test_database_url):
    config = Config("alembic.ini")
    config.attributes["url"] = test_database_url
    command.check(config)  # fails when a model was changed without a migration
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.mark.parametrize(
    ("role", "in_school", "values"),
    [
        (Role.SUPER_ADMIN, True, {"email": "a@example.com"}),
        (Role.TEACHER, False, {"email": "a@example.com"}),
        (Role.TEACHER, True, {}),
        (Role.TEACHER, True, {"email": "A@example.com"}),
        (Role.TEACHER, True, {"email": "a@example.com", "administrative_scope": Scope.JHS}),
        (Role.SCHOOL_ADMIN, True, {"email": "a@example.com"}),
        (Role.STUDENT, True, {}),
        (Role.STUDENT, True, {"username": "looks@like.email"}),
    ],
)
def test_database_refuses_impossible_users(db, school, role, in_school, values):
    with pytest.raises(IntegrityError):
        add_user(db, role, school if in_school else None, **values)


@pytest.mark.parametrize("change", [{"code": "abc"}, {"code": "AB"}, {"code": "SAMPLE 1"}])
def test_database_refuses_a_badly_formed_school_code(db, school, change):
    for name, value in change.items():
        setattr(school, name, value)
    with pytest.raises(IntegrityError):
        db.commit()


def test_school_type_is_stored_as_the_contract_writes_it(db, school):
    assert db.scalar(text("SELECT school_type FROM schools")) == SchoolType.JHS_SHS.value

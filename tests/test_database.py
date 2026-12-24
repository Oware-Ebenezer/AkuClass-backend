"""These need PostgreSQL and are skipped without it."""

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db


def test_health_reaches_the_database(app, client, db_engine):
    def test_db():
        with Session(db_engine) as session:
            yield session

    app.dependency_overrides[get_db] = test_db
    answer = client.get("/api/v1/health")
    assert (answer.status_code, answer.json()) == (200, {"success": True, "data": {"status": "ok"}})


def test_database_uses_utc_and_utf8(db_engine):
    with db_engine.connect() as c:
        assert c.scalar(text("SHOW timezone")) == "UTC"
        assert c.scalar(text("SHOW server_encoding")) == "UTF8"


def test_migrations_match_the_models(db_engine, test_database_url):
    config = Config("alembic.ini")
    config.attributes["url"] = test_database_url
    command.upgrade(config, "head")
    command.check(config)  # fails when a model was changed without a migration

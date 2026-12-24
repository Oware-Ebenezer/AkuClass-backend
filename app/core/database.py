"""Database engine and the session each request uses."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings


def make_engine(url: URL) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,  # replaces connections that died while idle
        hide_parameters=True,  # keeps names and other data out of error logs
        connect_args={"connect_timeout": 5, "options": "-c timezone=UTC"},  # contract §3.5
    )


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().database_url)


def get_db() -> Iterator[Session]:
    """One session per request. Services commit; anything not committed is undone when the session closes."""
    with Session(get_engine()) as session:
        yield session


Db = Annotated[Session, Depends(get_db)]

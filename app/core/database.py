"""Database engine and the session each request uses."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session


def make_engine(url: URL) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,  # replaces connections that died while idle
        hide_parameters=True,  # keeps names and other data out of error logs
        connect_args={"connect_timeout": 5, "options": "-c timezone=UTC"},  # contract §3.5
    )


def open_session(engine: Engine) -> Session:
    return Session(engine, expire_on_commit=False)


def get_db(request: Request) -> Iterator[Session]:
    """One session per request. Controllers commit; anything not committed is undone when the session closes."""
    with open_session(request.app.state.engine) as session:
        yield session


Db = Annotated[Session, Depends(get_db)]

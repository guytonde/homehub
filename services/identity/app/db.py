import os
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


@cache
def engine() -> Engine:
    return create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


@cache
def _sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with _sessionmaker()() as session:
        yield session


def utcnow() -> datetime:
    return datetime.now(UTC)

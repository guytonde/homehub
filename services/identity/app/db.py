import os
import uuid
from collections.abc import Iterator
from functools import cache

from sqlalchemy import BINARY, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.types import TypeDecorator


class UUIDBinary(TypeDecorator):
    """UUID stored as BINARY(16), half the size of the CHAR(36) form."""

    impl = BINARY(16)
    cache_ok = True

    def process_bind_param(self, value: uuid.UUID | None, dialect) -> bytes | None:
        return value.bytes if value is not None else None

    def process_result_value(self, value: bytes | None, dialect) -> uuid.UUID | None:
        return uuid.UUID(bytes=value) if value is not None else None


@cache
def engine() -> Engine:
    return create_engine(
        os.environ["DATABASE_URL"],
        pool_pre_ping=True,
        # Store and compare every DATETIME in UTC, whatever the server's zone is.
        connect_args={"init_command": "SET time_zone = '+00:00'"},
    )


@cache
def _sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with _sessionmaker()() as session:
        yield session

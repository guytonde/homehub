"""ORM models for the tables identity owns.

The schema itself lives in db/migrations. tests/test_schema.py fails if these
models drift from it.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BINARY,
    JSON,
    VARBINARY,
    Enum,
    ForeignKey,
    LargeBinary,
    MetaData,
    String,
    text,
)
from sqlalchemy.dialects.mysql import DATETIME, INTEGER
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db import UUIDBinary

TS = DATETIME(fsp=6)
NOW = text("CURRENT_TIMESTAMP(6)")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
        }
    )


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUIDBinary, primary_key=True, default=uuid.uuid7)


def created_at() -> Mapped[datetime]:
    return mapped_column(TS, server_default=NOW)


def ref(target: str, *, ondelete: str = "CASCADE", nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        UUIDBinary, ForeignKey(f"{target}.id", ondelete=ondelete), index=True, nullable=nullable
    )


class Role(enum.StrEnum):
    owner = "owner"
    admin = "admin"
    member = "member"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = created_at()


class Passkey(Base):
    __tablename__ = "passkeys"

    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = ref("users")
    credential_id: Mapped[bytes] = mapped_column(VARBINARY(1023), unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(INTEGER(unsigned=True), server_default="0")
    transports: Mapped[list[str] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = created_at()
    last_used_at: Mapped[datetime | None] = mapped_column(TS)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = ref("users")
    mls_credential: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = created_at()
    revoked_at: Mapped[datetime | None] = mapped_column(TS)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = ref("users")
    device_id: Mapped[uuid.UUID | None] = ref("devices", nullable=True)
    token_hash: Mapped[bytes] = mapped_column(BINARY(32), unique=True)
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime] = mapped_column(TS)
    revoked_at: Mapped[datetime | None] = mapped_column(TS)


class Family(Base):
    __tablename__ = "families"

    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = created_at()


class Membership(Base):
    __tablename__ = "memberships"

    family_id: Mapped[uuid.UUID] = mapped_column(
        UUIDBinary, ForeignKey("families.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUIDBinary, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[Role] = mapped_column(
        Enum(Role, name="membership_role", values_callable=lambda e: [m.value for m in e]),
        server_default=Role.member.value,
    )
    joined_at: Mapped[datetime] = mapped_column(TS, server_default=NOW)


class Invite(Base):
    __tablename__ = "invites"

    id: Mapped[uuid.UUID] = pk()
    family_id: Mapped[uuid.UUID] = ref("families")
    token_hash: Mapped[bytes] = mapped_column(BINARY(32), unique=True)
    created_by: Mapped[uuid.UUID | None] = ref("users", ondelete="SET NULL", nullable=True)
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime] = mapped_column(TS)
    used_at: Mapped[datetime | None] = mapped_column(TS)

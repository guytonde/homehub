"""ORM models for the tables identity owns.

The schema itself lives in db/migrations. tests/test_schema.py fails if these
models drift from it.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    String,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TS = DateTime(timezone=True)
NOW = text("now()")
NEW_ID = text("uuidv7()")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
        }
    )


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid7, server_default=NEW_ID)


def created_at() -> Mapped[datetime]:
    return mapped_column(TS, server_default=NOW)


def ref(target: str, *, ondelete: str = "CASCADE", nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        Uuid, ForeignKey(f"{target}.id", ondelete=ondelete), index=True, nullable=nullable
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
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(BigInteger, server_default="0")
    transports: Mapped[list[str] | None] = mapped_column(JSONB)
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
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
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
    __table_args__ = (Index("ix_memberships_user_id", "user_id", "family_id"),)

    family_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("families.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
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
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_by: Mapped[uuid.UUID | None] = ref("users", ondelete="SET NULL", nullable=True)
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime] = mapped_column(TS)
    used_at: Mapped[datetime | None] = mapped_column(TS)


class AuthChallenge(Base):
    __tablename__ = "auth_challenges"

    id: Mapped[uuid.UUID] = pk()
    purpose: Mapped[str] = mapped_column(Enum("register", "login", name="challenge_purpose"))
    challenge: Mapped[bytes] = mapped_column(LargeBinary)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(TS, index=True)

"""identity tables: users, passkeys, devices, sessions, families, memberships, invites

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Ids are UUIDv7 stored as BINARY(16): time ordered, so inserts append to the index.
ID = sa.BINARY(16)
TS = mysql.DATETIME(fsp=6)  # always UTC; connections set time_zone = '+00:00'
NOW = sa.text("CURRENT_TIMESTAMP(6)")
SHA256 = sa.BINARY(32)


def created_at() -> sa.Column:
    return sa.Column("created_at", TS, nullable=False, server_default=NOW)


def fk(col: str, target: str, table: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [col], [f"{target}.id"], name=f"fk_{table}_{col}", ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", ID, primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=False),
        created_at(),
        # The default collation is case insensitive, so this also blocks Bob@x vs bob@x.
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "passkeys",
        sa.Column("id", ID, primary_key=True),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("credential_id", sa.VARBINARY(1023), nullable=False),  # WebAuthn max
        sa.Column("public_key", sa.LargeBinary, nullable=False),  # COSE key
        sa.Column("sign_count", mysql.INTEGER(unsigned=True), nullable=False, server_default="0"),
        sa.Column("transports", sa.JSON),
        created_at(),
        sa.Column("last_used_at", TS),
        fk("user_id", "users", "passkeys"),
        sa.UniqueConstraint("credential_id", name="uq_passkeys_credential_id"),
        sa.Index("ix_passkeys_user_id", "user_id"),
    )

    # One row per browser. mls_credential is filled in once the browser sets up MLS.
    op.create_table(
        "devices",
        sa.Column("id", ID, primary_key=True),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("mls_credential", sa.LargeBinary),
        created_at(),
        sa.Column("revoked_at", TS),
        fk("user_id", "users", "devices"),
        sa.Index("ix_devices_user_id", "user_id"),
    )

    # Backs refresh tokens. Only a hash of the token is stored; it rotates on each refresh.
    # device_id is null for sessions that aren't tied to an MLS device (OIDC, later).
    op.create_table(
        "sessions",
        sa.Column("id", ID, primary_key=True),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("device_id", ID),
        sa.Column("token_hash", SHA256, nullable=False),
        created_at(),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("revoked_at", TS),
        fk("user_id", "users", "sessions"),
        fk("device_id", "devices", "sessions"),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        sa.Index("ix_sessions_user_id", "user_id"),
        sa.Index("ix_sessions_device_id", "device_id"),
    )

    op.create_table(
        "families",
        sa.Column("id", ID, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        created_at(),
    )

    # The primary key answers "who is in this family"; the user_id index answers
    # "which families am I in" (InnoDB appends family_id to it for free).
    op.create_table(
        "memberships",
        sa.Column("family_id", ID, primary_key=True),
        sa.Column("user_id", ID, primary_key=True),
        sa.Column(
            "role",
            sa.Enum("owner", "admin", "member", name="membership_role"),
            nullable=False,
            server_default="member",
        ),
        sa.Column("joined_at", TS, nullable=False, server_default=NOW),
        fk("family_id", "families", "memberships"),
        fk("user_id", "users", "memberships"),
        sa.Index("ix_memberships_user_id", "user_id"),
    )

    op.create_table(
        "invites",
        sa.Column("id", ID, primary_key=True),
        sa.Column("family_id", ID, nullable=False),
        sa.Column("token_hash", SHA256, nullable=False),
        sa.Column("created_by", ID),
        created_at(),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_at", TS),
        fk("family_id", "families", "invites"),
        fk("created_by", "users", "invites", ondelete="SET NULL"),
        sa.UniqueConstraint("token_hash", name="uq_invites_token_hash"),
        sa.Index("ix_invites_family_id", "family_id"),
        sa.Index("ix_invites_created_by", "created_by"),
    )


def downgrade() -> None:
    for table in ("invites", "memberships", "families", "sessions", "devices", "passkeys", "users"):
        op.drop_table(table)

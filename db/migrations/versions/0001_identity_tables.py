"""identity tables: users, passkeys, devices, sessions, families, memberships, invites

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# UUIDv7 ids are time ordered, so inserts land at the end of each index. The
# app makes them; the server default (Postgres 18+) covers raw SQL like seeding.
ID = sa.Uuid()
NEW_ID = sa.text("uuidv7()")
TS = sa.DateTime(timezone=True)
NOW = sa.text("now()")

ROLE = pg.ENUM("owner", "admin", "member", name="membership_role", create_type=False)


def id_col() -> sa.Column:
    return sa.Column("id", ID, primary_key=True, server_default=NEW_ID)


def created_at() -> sa.Column:
    return sa.Column("created_at", TS, nullable=False, server_default=NOW)


def fk(col: str, target: str, table: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [col], [f"{target}.id"], name=f"fk_{table}_{col}", ondelete=ondelete
    )


def sha256_check(table: str, col: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"octet_length({col}) = 32", name=f"ck_{table}_{col}_len")


def upgrade() -> None:
    op.create_table(
        "users",
        id_col(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=False),
        created_at(),
        sa.UniqueConstraint("email", name="uq_users_email"),
        # The app lowercases emails; this makes sure nothing else sneaks in Bob@x next to bob@x.
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
    )

    op.create_table(
        "passkeys",
        id_col(),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("credential_id", sa.LargeBinary, nullable=False),
        sa.Column("public_key", sa.LargeBinary, nullable=False),  # COSE key
        sa.Column("sign_count", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("transports", pg.JSONB),
        created_at(),
        sa.Column("last_used_at", TS),
        fk("user_id", "users", "passkeys"),
        sa.UniqueConstraint("credential_id", name="uq_passkeys_credential_id"),
        sa.CheckConstraint(
            "octet_length(credential_id) <= 1023", name="ck_passkeys_credential_id_len"
        ),  # WebAuthn max
        sa.CheckConstraint("sign_count >= 0", name="ck_passkeys_sign_count"),
        sa.Index("ix_passkeys_user_id", "user_id"),
    )

    # One row per browser. mls_credential is filled in once the browser sets up MLS.
    op.create_table(
        "devices",
        id_col(),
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
        id_col(),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("device_id", ID),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        created_at(),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("revoked_at", TS),
        fk("user_id", "users", "sessions"),
        fk("device_id", "devices", "sessions"),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        sha256_check("sessions", "token_hash"),
        sa.Index("ix_sessions_user_id", "user_id"),
        sa.Index("ix_sessions_device_id", "device_id"),
    )

    op.create_table(
        "families",
        id_col(),
        sa.Column("name", sa.String(100), nullable=False),
        created_at(),
    )

    # The primary key answers "who is in this family". (user_id, family_id)
    # answers "which families am I in" from the index alone, no table lookup.
    ROLE.create(op.get_bind())
    op.create_table(
        "memberships",
        sa.Column("family_id", ID, primary_key=True),
        sa.Column("user_id", ID, primary_key=True),
        sa.Column("role", ROLE, nullable=False, server_default="member"),
        sa.Column("joined_at", TS, nullable=False, server_default=NOW),
        fk("family_id", "families", "memberships"),
        fk("user_id", "users", "memberships"),
        sa.Index("ix_memberships_user_id", "user_id", "family_id"),
    )

    op.create_table(
        "invites",
        id_col(),
        sa.Column("family_id", ID, nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("created_by", ID),
        created_at(),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_at", TS),
        fk("family_id", "families", "invites"),
        fk("created_by", "users", "invites", ondelete="SET NULL"),
        sa.UniqueConstraint("token_hash", name="uq_invites_token_hash"),
        sha256_check("invites", "token_hash"),
        sa.Index("ix_invites_family_id", "family_id"),
        sa.Index("ix_invites_created_by", "created_by"),
    )


def downgrade() -> None:
    for table in ("invites", "memberships", "families", "sessions", "devices", "passkeys", "users"):
        op.drop_table(table)
    ROLE.drop(op.get_bind())

"""auth_challenges: single-use WebAuthn challenges

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PURPOSE = pg.ENUM("register", "login", name="challenge_purpose", create_type=False)


def upgrade() -> None:
    # A passkey ceremony is two requests: the server hands out a challenge, the
    # browser signs it. The row lives between the two and is deleted when used,
    # so a signed response can't be replayed. Kept in the database rather than
    # memory so it works with more than one identity replica.
    PURPOSE.create(op.get_bind())
    op.create_table(
        "auth_challenges",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("purpose", PURPOSE, nullable=False),
        sa.Column("challenge", sa.LargeBinary, nullable=False),
        sa.Column("data", pg.JSONB),  # pending sign-up details, until the user row exists
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Index("ix_auth_challenges_expires_at", "expires_at"),  # for sweeping old ones
    )


def downgrade() -> None:
    op.drop_table("auth_challenges")
    PURPOSE.drop(op.get_bind())

"""Checks that the ORM models match what the migrations actually built.

Needs a migrated Postgres, so it's skipped unless DATABASE_URL is set:

    docker compose up -d postgres migrate
    DATABASE_URL=postgresql+psycopg://familyhub:familyhub@127.0.0.1:5432/familyhub pytest
"""

import os
import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select

from app import db
from app.models import Base, Family, Membership, Role, User

pytestmark = pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs Postgres")


def test_models_match_migrations():
    ours = set(Base.metadata.tables)

    def only_our_tables(obj, name, type_, reflected, compare_to):
        table = obj if type_ == "table" else getattr(obj, "table", None)
        return table is None or table.name in ours

    with db.engine().connect() as conn:
        ctx = MigrationContext.configure(
            conn, opts={"compare_type": True, "include_object": only_our_tables}
        )
        assert compare_metadata(ctx, Base.metadata) == []


def test_uuid_and_enum_round_trip():
    with db._sessionmaker()() as s:
        user = User(email=f"{uuid.uuid4().hex}@example.com", display_name="Test")
        family = Family(name="Test family")
        s.add_all([user, family])
        s.flush()
        s.add(Membership(family_id=family.id, user_id=user.id, role=Role.owner))
        s.flush()

        row = s.scalars(select(Membership).where(Membership.user_id == user.id)).one()
        assert row.family_id == family.id
        assert row.role is Role.owner
        assert user.id.version == 7
        s.rollback()

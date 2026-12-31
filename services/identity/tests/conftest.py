import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.applications import Starlette
from starlette.routing import Mount

from app import db as dbmod
from app.invites import create_invite
from app.main import app
from app.models import Family


@pytest.fixture
def db():
    """A session whose every change is rolled back when the test ends.

    The app's commits turn into savepoints inside one outer transaction, so
    tests can run against the dev database without leaving anything behind.
    """
    if "DATABASE_URL" not in os.environ:
        pytest.skip("needs Postgres (set DATABASE_URL)")
    conn = dbmod.engine().connect()
    outer = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    outer.rollback()
    conn.close()


@pytest.fixture
def client(db):
    """The app mounted under /api/identity, the way Envoy serves it, so the
    refresh cookie's path behaves like it does in a browser."""
    app.dependency_overrides[dbmod.get_db] = lambda: db
    edge = Starlette(routes=[Mount("/api/identity", app=app)])
    with TestClient(edge, base_url="https://localhost") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def new_invite(db):
    """Makes an invite to a fresh family; returns (family_id, token)."""

    def make(family_id: uuid.UUID | None = None) -> tuple[uuid.UUID, str]:
        if family_id is None:
            family = Family(name="Test family")
            db.add(family)
            db.flush()
            family_id = family.id
        token = create_invite(db, family_id, created_by=None)
        db.flush()
        return family_id, token

    return make

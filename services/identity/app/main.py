import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import auth
from app.db import get_db
from app.models import Family, Membership, Role, User
from app.tokens import CurrentCaller

app = FastAPI(title="Family Hub identity")
app.include_router(auth.router)

DB = Annotated[Session, Depends(get_db)]


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok", "service": "identity"}


@app.get("/readyz")
def readyz(db: DB) -> dict[str, str]:
    """Readiness: the process can reach Postgres."""
    try:
        db.execute(text("SELECT 1"))
    except OperationalError:
        raise HTTPException(503, "database unavailable")
    return {"status": "ready"}


class FamilyOut(BaseModel):
    id: uuid.UUID
    name: str
    role: Role


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    device_id: uuid.UUID | None
    families: list[FamilyOut]


@app.get("/me")
def me(caller: CurrentCaller, db: DB) -> MeOut:
    user = db.get(User, caller.user_id)
    if user is None:
        raise HTTPException(401, "account no longer exists")
    rows = db.execute(
        select(Family.id, Family.name, Membership.role)
        .join(Membership, Membership.family_id == Family.id)
        .where(Membership.user_id == user.id)
        .order_by(Family.name)
    )
    return MeOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        device_id=caller.device_id,
        families=[FamilyOut(id=r.id, name=r.name, role=r.role) for r in rows],
    )

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import get_db

app = FastAPI(title="Family Hub identity")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok", "service": "identity"}


@app.get("/readyz")
def readyz(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Readiness: the process can reach MySQL."""
    try:
        db.execute(text("SELECT 1"))
    except OperationalError:
        raise HTTPException(503, "database unavailable")
    return {"status": "ready"}

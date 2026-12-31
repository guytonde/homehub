"""Invite links. The token is shown once; only its hash is stored."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import utcnow
from app.models import Invite
from app.tokens import hash_secret, new_secret


def create_invite(db: Session, family_id: uuid.UUID, created_by: uuid.UUID | None) -> str:
    """Adds an invite to the session and returns the token for the link."""
    token, token_hash = new_secret()
    db.add(
        Invite(
            family_id=family_id,
            token_hash=token_hash,
            created_by=created_by,
            expires_at=utcnow() + settings().invite_ttl,
        )
    )
    return token


def invite_link(token: str) -> str:
    return f"{settings().public_url}/join?invite={token}"


def find_usable(db: Session, token: str) -> Invite | None:
    return db.scalars(
        select(Invite).where(
            Invite.token_hash == hash_secret(token),
            Invite.used_at.is_(None),
            Invite.expires_at > utcnow(),
        )
    ).one_or_none()


def redeem(db: Session, invite_id: uuid.UUID) -> uuid.UUID | None:
    """Marks the invite used and returns its family. None if someone else got
    there first or it expired.

    A conditional UPDATE rather than read-then-write, so two people racing on
    the same link can't both get in.
    """
    now = utcnow()
    return db.scalar(
        update(Invite)
        .where(Invite.id == invite_id, Invite.used_at.is_(None), Invite.expires_at > now)
        .values(used_at=now)
        .returning(Invite.family_id)
    )

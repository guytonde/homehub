"""Access tokens (short-lived JWTs) and refresh tokens (opaque, stored hashed).

Access tokens are HS512: an HMAC with a 512-bit secret that identity and Envoy
share. Symmetric MACs hold up against quantum computers, unlike ES256/RS256,
whose signatures one could forge. The cost is that anything holding the secret
can mint tokens, so only identity and Envoy get it; other services trust the
user headers Envoy sets.

Refresh tokens are random bytes; the sessions table keeps their SHA-256, so a
database leak doesn't hand out live sessions.
"""

import base64
import hashlib
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

log = logging.getLogger(__name__)

ALG = "HS512"
MIN_SECRET_BYTES = 64


@cache
def jwt_secret() -> bytes:
    encoded = settings().jwt_secret
    if not encoded:
        log.warning("JWT_SECRET not set, using a throwaway key")
        return secrets.token_bytes(MIN_SECRET_BYTES)
    secret = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    if len(secret) < MIN_SECRET_BYTES:
        raise ValueError(f"JWT_SECRET must decode to at least {MIN_SECRET_BYTES} bytes")
    return secret


def issue_access_token(user_id: uuid.UUID, session_id: uuid.UUID, device_id: uuid.UUID | None) -> str:
    s = settings()
    now = datetime.now(UTC)
    claims = {
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": now,
        "exp": now + s.access_ttl,
    }
    if device_id:
        claims["did"] = str(device_id)
    return jwt.encode(claims, jwt_secret(), algorithm=ALG)


def new_secret() -> tuple[str, bytes]:
    """A random token for the client and the hash to store in its place."""
    token = secrets.token_urlsafe(32)
    return token, hash_secret(token)


def hash_secret(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@dataclass(frozen=True)
class Caller:
    user_id: uuid.UUID
    session_id: uuid.UUID
    device_id: uuid.UUID | None


_bearer = HTTPBearer(auto_error=False)


def current_caller(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Caller:
    """FastAPI dependency: the signed-in caller, from the Authorization header.

    Envoy checks the same token at the edge. Identity holds the secret anyway, so
    it checks again; a request that skips Envoy still gets nowhere.
    """
    if creds is None:
        raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})
    s = settings()
    try:
        claims = jwt.decode(
            creds.credentials,
            jwt_secret(),
            algorithms=[ALG],  # pinned, so a token can't pick a weaker algorithm
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
        )
    except jwt.InvalidTokenError:
        raise HTTPException(401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    did = claims.get("did")
    return Caller(uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]), uuid.UUID(did) if did else None)


CurrentCaller = Annotated[Caller, Depends(current_caller)]

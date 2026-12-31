"""Settings, read once from the environment. Defaults suit local development."""

import os
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    # WebAuthn. RP_ID is the domain passkeys are bound to; origins are where the
    # web app is served from (Envoy, plus Vite's dev server).
    rp_id: str = os.environ.get("RP_ID", "localhost")
    rp_name: str = os.environ.get("RP_NAME", "Family Hub")
    origins: list[str] = field(
        default_factory=lambda: _list("ORIGINS", "http://localhost:8080,http://localhost:5173")
    )
    public_url: str = os.environ.get("PUBLIC_URL", "http://localhost:8080")

    # Tokens. JWT_SECRET is 64+ random bytes, base64url, shared with Envoy. Without
    # it a throwaway key is made at startup, which is fine for dev: access tokens
    # are short and refresh tokens don't use it.
    jwt_secret: str | None = os.environ.get("JWT_SECRET")
    jwt_issuer: str = os.environ.get("JWT_ISSUER", "familyhub-identity")
    jwt_audience: str = "familyhub"
    access_ttl: timedelta = timedelta(minutes=10)
    session_ttl: timedelta = timedelta(days=30)
    challenge_ttl: timedelta = timedelta(minutes=5)
    invite_ttl: timedelta = timedelta(days=7)

    # Browsers treat http://localhost as secure, so this can stay on in dev.
    cookie_secure: bool = os.environ.get("COOKIE_SECURE", "true") == "true"


@cache
def settings() -> Settings:
    return Settings()

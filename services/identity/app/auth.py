"""Passkey sign-up and login, refresh and logout.

Each passkey ceremony is two calls: /options returns a challenge for the
browser to pass to navigator.credentials, /verify checks what came back.
Sign-up always needs an invite; there is no public registration.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Row, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, options_to_json_dict
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app import invites
from app.config import settings
from app.db import get_db, utcnow
from app.models import AuthChallenge, Device, Family, Membership, Passkey, Role, User
from app.models import Session as SessionRow
from app.tokens import hash_secret, issue_access_token, new_secret

router = APIRouter(prefix="/auth", tags=["auth"])
DB = Annotated[Session, Depends(get_db)]

REFRESH_COOKIE = "fh_refresh"
# The path the browser sees, i.e. after Envoy's /api/identity prefix. Keeping
# the cookie this narrow means it's only ever sent to refresh and logout.
REFRESH_COOKIE_PATH = "/api/identity/auth"


# --- request and response bodies ---------------------------------------------


class RegisterOptionsIn(BaseModel):
    invite_token: str
    email: str = Field(max_length=320)
    display_name: str = Field(min_length=1, max_length=100)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        v = v.strip().lower()
        local, _, domain = v.partition("@")
        if not local or "." not in domain:
            raise ValueError("not an email address")
        return v

    @field_validator("display_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("display name can't be blank")
        return v.strip()


class VerifyIn(BaseModel):
    challenge_id: uuid.UUID
    credential: dict[str, Any]  # PublicKeyCredential, as JSON from the browser
    device_id: uuid.UUID | None = None  # the browser's existing device, if it has one


class OptionsOut(BaseModel):
    challenge_id: uuid.UUID
    options: dict[str, Any]


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    user: UserOut
    device_id: uuid.UUID


class AccessOut(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int


# --- helpers -----------------------------------------------------------------


def _new_challenge(db: Session, purpose: str, challenge: bytes, data: dict | None = None) -> uuid.UUID:
    now = utcnow()
    # Sweep a few stale ones while we're here; abandoned ceremonies pile up otherwise.
    db.execute(delete(AuthChallenge).where(AuthChallenge.expires_at < now))
    row = AuthChallenge(
        purpose=purpose, challenge=challenge, data=data, expires_at=now + settings().challenge_ttl
    )
    db.add(row)
    db.commit()
    return row.id


def _take_challenge(db: Session, challenge_id: uuid.UUID, purpose: str) -> Row:
    """Deletes a challenge and hands back what it held, in one statement.

    DELETE ... RETURNING means two requests racing on the same challenge can't
    both get it: one deletes the row, the other finds nothing.
    """
    row = db.execute(
        delete(AuthChallenge)
        .where(AuthChallenge.id == challenge_id)
        .returning(
            AuthChallenge.purpose,
            AuthChallenge.challenge,
            AuthChallenge.data,
            AuthChallenge.expires_at,
        )
    ).one_or_none()
    db.commit()
    if row is None:
        raise HTTPException(400, "unknown or already used challenge")
    if row.purpose != purpose or row.expires_at < utcnow():
        raise HTTPException(400, "challenge expired, start again")
    return row


def _start_session(db: Session, response: Response, user: User, device: Device) -> TokenOut:
    s = settings()
    token, token_hash = new_secret()
    session = SessionRow(
        user_id=user.id, device_id=device.id, token_hash=token_hash, expires_at=utcnow() + s.session_ttl
    )
    db.add(session)
    db.commit()
    _set_refresh_cookie(response, token)
    return TokenOut(
        access_token=issue_access_token(user.id, session.id, device.id),
        expires_in=int(s.access_ttl.total_seconds()),
        user=UserOut(id=user.id, email=user.email, display_name=user.display_name),
        device_id=device.id,
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=int(settings().session_ttl.total_seconds()),
        path=REFRESH_COOKIE_PATH,
        httponly=True,  # page scripts never see it
        secure=settings().cookie_secure,
        samesite="strict",  # and other sites can't make the browser send it
    )


# --- sign-up -------------------------------------------------------------------


@router.post("/register/options")
def register_options(body: RegisterOptionsIn, db: DB) -> OptionsOut:
    invite = invites.find_usable(db, body.invite_token)
    if invite is None:
        raise HTTPException(410, "this invite is used up or expired")
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(409, "that email already has an account, sign in instead")

    s = settings()
    user_id = uuid.uuid7()
    opts = generate_registration_options(
        rp_id=s.rp_id,
        rp_name=s.rp_name,
        user_id=user_id.bytes,  # the passkey's user handle, sent back on every login
        user_name=body.email,
        user_display_name=body.display_name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,  # discoverable, so login needs no email
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    pending = {
        "user_id": str(user_id),
        "email": body.email,
        "display_name": body.display_name,
        "invite_id": str(invite.id),
    }
    challenge_id = _new_challenge(db, "register", opts.challenge, pending)
    return OptionsOut(challenge_id=challenge_id, options=options_to_json_dict(opts))


@router.post("/register/verify")
def register_verify(body: VerifyIn, db: DB, response: Response) -> TokenOut:
    ch = _take_challenge(db, body.challenge_id, "register")
    s = settings()
    try:
        cred = verify_registration_response(
            credential=body.credential,
            expected_challenge=ch.challenge,
            expected_rp_id=s.rp_id,
            expected_origin=s.origins,
            require_user_verification=True,
        )
    except WebAuthnException as e:
        raise HTTPException(400, f"passkey check failed: {e}")

    pending = ch.data or {}
    family_id = invites.redeem(db, uuid.UUID(pending["invite_id"]))
    if family_id is None:
        db.rollback()
        raise HTTPException(410, "this invite is used up or expired")

    # Lock the family row so two people joining an empty family at once can't
    # both become owner.
    db.scalars(select(Family).where(Family.id == family_id).with_for_update()).one()
    has_members = db.scalar(
        select(Membership.user_id).where(Membership.family_id == family_id).limit(1)
    )

    user = User(
        id=uuid.UUID(pending["user_id"]), email=pending["email"], display_name=pending["display_name"]
    )
    device = Device(user_id=user.id)
    passkey = Passkey(
        user_id=user.id,
        credential_id=cred.credential_id,
        public_key=cred.credential_public_key,
        sign_count=cred.sign_count,
        transports=body.credential.get("response", {}).get("transports"),
    )
    membership = Membership(
        family_id=family_id,
        user_id=user.id,
        role=Role.member if has_members else Role.owner,
    )
    try:
        db.add(user)
        db.flush()  # the users row has to exist before the rows that point at it
        db.add_all([device, passkey, membership])
        db.flush()
    except IntegrityError:  # someone took the email or passkey since /options
        db.rollback()
        raise HTTPException(409, "that email or passkey is already registered")
    return _start_session(db, response, user, device)


# --- login ---------------------------------------------------------------------


@router.post("/login/options")
def login_options(db: DB) -> OptionsOut:
    # No allow-list: the browser offers whichever passkeys it has for this site.
    opts = generate_authentication_options(
        rp_id=settings().rp_id, user_verification=UserVerificationRequirement.REQUIRED
    )
    challenge_id = _new_challenge(db, "login", opts.challenge)
    return OptionsOut(challenge_id=challenge_id, options=options_to_json_dict(opts))


@router.post("/login/verify")
def login_verify(body: VerifyIn, db: DB, response: Response) -> TokenOut:
    ch = _take_challenge(db, body.challenge_id, "login")
    bad = HTTPException(401, "passkey not recognised")
    try:
        credential_id = base64url_to_bytes(body.credential["rawId"])
    except (KeyError, TypeError, ValueError):
        raise bad
    passkey = db.scalars(select(Passkey).where(Passkey.credential_id == credential_id)).one_or_none()
    if passkey is None:
        raise bad

    s = settings()
    try:
        result = verify_authentication_response(
            credential=body.credential,
            expected_challenge=ch.challenge,
            expected_rp_id=s.rp_id,
            expected_origin=s.origins,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException:
        raise bad
    # The user handle is optional in the response, but if it's there it must match.
    handle = body.credential.get("response", {}).get("userHandle")
    if handle and base64url_to_bytes(handle) != passkey.user_id.bytes:
        raise bad

    passkey.sign_count = result.new_sign_count
    passkey.last_used_at = utcnow()
    user = db.get(User, passkey.user_id)

    # Reuse this browser's device if it still has a live one, otherwise make one.
    # A new device can't read messages until another device adds it to MLS.
    device = None
    if body.device_id:
        device = db.scalars(
            select(Device).where(
                Device.id == body.device_id, Device.user_id == user.id, Device.revoked_at.is_(None)
            )
        ).one_or_none()
    if device is None:
        device = Device(user_id=user.id)
        db.add(device)
        db.flush()
    return _start_session(db, response, user, device)


# --- refresh and logout ----------------------------------------------------------


@router.post("/refresh")
def refresh(
    db: DB, response: Response, fh_refresh: Annotated[str | None, Cookie()] = None
) -> AccessOut:
    """Swaps a refresh token for a new access token and a new refresh token."""
    if not fh_refresh:
        raise HTTPException(401, "not signed in")
    s = settings()
    now = utcnow()
    old_hash = hash_secret(fh_refresh)
    session = db.scalars(
        select(SessionRow).where(
            SessionRow.token_hash == old_hash,
            SessionRow.revoked_at.is_(None),
            SessionRow.expires_at > now,
        )
    ).one_or_none()
    if session is None:
        response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
        raise HTTPException(401, "session ended, sign in again")

    token, new_hash = new_secret()
    # Conditional on the old hash, so if two refreshes race only one wins.
    swapped = db.execute(
        update(SessionRow)
        .where(SessionRow.id == session.id, SessionRow.token_hash == old_hash)
        .values(token_hash=new_hash, expires_at=now + s.session_ttl)
    ).rowcount
    db.commit()
    if swapped != 1:
        raise HTTPException(401, "session ended, sign in again")

    _set_refresh_cookie(response, token)
    return AccessOut(
        access_token=issue_access_token(session.user_id, session.id, session.device_id),
        expires_in=int(s.access_ttl.total_seconds()),
    )


@router.post("/logout", status_code=204)
def logout(db: DB, response: Response, fh_refresh: Annotated[str | None, Cookie()] = None) -> None:
    if fh_refresh:
        db.execute(
            update(SessionRow)
            .where(SessionRow.token_hash == hash_secret(fh_refresh), SessionRow.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        db.commit()
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)

import secrets
import uuid

import jwt
from sqlalchemy import select

from app.models import Membership, Role
from app.models import Session as SessionRow
from tests.softauthn import SoftAuthenticator

API = "/api/identity"


def register(client, authn, invite, email="ana@example.com", name="Ana"):
    res = client.post(
        f"{API}/auth/register/options",
        json={"invite_token": invite, "email": email, "display_name": name},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return client.post(
        f"{API}/auth/register/verify",
        json={"challenge_id": body["challenge_id"], "credential": authn.create(body["options"])},
    )


def login(client, authn, device_id=None):
    body = client.post(f"{API}/auth/login/options").json()
    return client.post(
        f"{API}/auth/login/verify",
        json={
            "challenge_id": body["challenge_id"],
            "credential": authn.get(body["options"]),
            "device_id": str(device_id) if device_id else None,
        },
    )


def me(client, token):
    return client.get(f"{API}/me", headers={"Authorization": f"Bearer {token}"})


def test_first_person_on_an_invite_becomes_owner_and_can_log_back_in(client, new_invite):
    family_id, invite = new_invite()
    authn = SoftAuthenticator()

    res = register(client, authn, invite)
    assert res.status_code == 200, res.text
    signup = res.json()
    profile = me(client, signup["access_token"]).json()
    assert profile["email"] == "ana@example.com"
    assert profile["families"] == [{"id": str(family_id), "name": "Test family", "role": "owner"}]

    # Same browser logging in again keeps its device.
    res = login(client, authn, device_id=signup["device_id"])
    assert res.status_code == 200, res.text
    assert res.json()["device_id"] == signup["device_id"]
    assert res.json()["user"]["id"] == signup["user"]["id"]

    # A browser with no device id gets a new one.
    assert login(client, authn).json()["device_id"] != signup["device_id"]


def test_later_joiners_are_members(client, db, new_invite):
    family_id, first = new_invite()
    _, second = new_invite(family_id)
    register(client, SoftAuthenticator(), first, "ana@example.com")
    res = register(client, SoftAuthenticator(), second, "ben@example.com", "Ben")
    assert res.status_code == 200, res.text

    ben = uuid.UUID(res.json()["user"]["id"])
    m = db.scalars(select(Membership).where(Membership.user_id == ben)).one()
    assert m.role is Role.member


def test_invite_works_once(client, new_invite):
    _, invite = new_invite()
    assert register(client, SoftAuthenticator(), invite).status_code == 200
    res = client.post(
        f"{API}/auth/register/options",
        json={"invite_token": invite, "email": "ben@example.com", "display_name": "Ben"},
    )
    assert res.status_code == 410


def test_no_invite_no_account(client):
    res = client.post(
        f"{API}/auth/register/options",
        json={"invite_token": "made-up", "email": "eve@example.com", "display_name": "Eve"},
    )
    assert res.status_code == 410


def test_email_already_taken(client, new_invite):
    family_id, first = new_invite()
    _, second = new_invite(family_id)
    register(client, SoftAuthenticator(), first, "ana@example.com")
    res = client.post(
        f"{API}/auth/register/options",
        json={"invite_token": second, "email": "  ANA@example.com ", "display_name": "Ana 2"},
    )
    assert res.status_code == 409


def test_challenge_cannot_be_replayed(client, new_invite):
    authn = SoftAuthenticator()
    _, invite = new_invite()
    register(client, authn, invite)

    body = client.post(f"{API}/auth/login/options").json()
    attempt = {"challenge_id": body["challenge_id"], "credential": authn.get(body["options"])}
    assert client.post(f"{API}/auth/login/verify", json=attempt).status_code == 200
    assert client.post(f"{API}/auth/login/verify", json=attempt).status_code == 400


def test_wrong_origin_is_rejected(client, new_invite):
    _, invite = new_invite()
    res = register(client, SoftAuthenticator(origin="https://evil.example"), invite)
    assert res.status_code == 400


def test_unknown_or_forged_passkey_is_rejected(client, new_invite):
    _, invite = new_invite()
    real = SoftAuthenticator()
    register(client, real, invite)

    # A passkey this server never registered.
    stranger = SoftAuthenticator()
    stranger.create({"rp": {"id": "localhost"}, "user": {"id": "AAAA"}, "challenge": "AAAA"})
    assert login(client, stranger).status_code == 401

    # Right credential id, wrong signature.
    body = client.post(f"{API}/auth/login/options").json()
    cred = real.get(body["options"])
    cred["response"]["signature"] = cred["response"]["signature"][::-1]
    res = client.post(
        f"{API}/auth/login/verify", json={"challenge_id": body["challenge_id"], "credential": cred}
    )
    assert res.status_code == 401


def test_refresh_rotates_and_logout_ends_the_session(client, db, new_invite):
    _, invite = new_invite()
    register(client, SoftAuthenticator(), invite)
    first_cookie = client.cookies["fh_refresh"]

    res = client.post(f"{API}/auth/refresh")
    assert res.status_code == 200
    assert me(client, res.json()["access_token"]).status_code == 200
    assert client.cookies["fh_refresh"] != first_cookie

    # Only hashes are stored, never the token itself.
    stored = db.scalars(select(SessionRow.token_hash)).all()
    assert client.cookies["fh_refresh"].encode() not in stored

    # The old token stopped working when it was rotated.
    current = client.cookies["fh_refresh"]
    assert refresh_with(client, first_cookie).status_code == 401

    # Logging out revokes the session, so its token is dead too.
    client.cookies.clear()
    res = client.post(f"{API}/auth/logout", headers={"Cookie": f"fh_refresh={current}"})
    assert res.status_code == 204
    assert refresh_with(client, current).status_code == 401


def refresh_with(client, token):
    client.cookies.clear()
    return client.post(f"{API}/auth/refresh", headers={"Cookie": f"fh_refresh={token}"})


def test_me_needs_a_valid_token(client):
    assert client.get(f"{API}/me").status_code == 401
    assert me(client, "not-a-jwt").status_code == 401


def test_tokens_must_be_hs512_with_our_secret(client, new_invite):
    _, invite = new_invite()
    token = register(client, SoftAuthenticator(), invite).json()["access_token"]
    claims = jwt.decode(token, options={"verify_signature": False})
    assert jwt.get_unverified_header(token)["alg"] == "HS512"

    forged = jwt.encode(claims, secrets.token_bytes(64), algorithm="HS512")
    assert me(client, forged).status_code == 401

    unsigned = jwt.encode(claims, None, algorithm="none")
    assert me(client, unsigned).status_code == 401


def test_no_key_endpoint_leaks_the_secret(client):
    assert client.get(f"{API}/.well-known/jwks.json").status_code == 404

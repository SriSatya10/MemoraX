"""Offline tests for Google Sign-In authentication and route protection."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import default_sources
from app.main import create_app
from app.repositories import InMemoryMemoryRepository
from app.services.auth import AuthUser, create_session_token, verify_session_token


def _fake_google_verifier(credential: str, audience: str):
    assert audience == "test-google-client-id.apps.googleusercontent.com"
    if credential == "valid-google-token":
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "sub": "google-user-123",
            "email": "evaluator@example.com",
            "email_verified": True,
            "name": "Hackathon Evaluator",
            "picture": "https://example.com/avatar.png",
        }
    if credential == "unverified-email-token":
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "sub": "google-user-456",
            "email": "unverified@example.com",
            "email_verified": False,
        }
    if credential == "wrong-issuer-token":
        return {
            "iss": "https://evil.example.com",
            "aud": audience,
            "sub": "google-user-789",
            "email": "evil@example.com",
            "email_verified": True,
        }
    raise ValueError("Invalid token signature")


def test_auth_disabled_by_default_allows_existing_routes() -> None:
    app = create_app(
        repo=InMemoryMemoryRepository(initial_sources=default_sources()),
        google_auth_enabled=False,
    )
    client = TestClient(app)

    cfg = client.get("/auth/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"auth_enabled": False, "google_client_id": None}

    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json() == {"auth_enabled": False, "user": None}

    assert client.get("/memories").status_code == 200
    assert client.post("/auth/google", json={"credential": "anything"}).status_code == 403


def test_auth_enabled_protects_routes_and_accepts_verified_google_login() -> None:
    secret = "test-super-secret-signing-key-should-never-leak"
    client_id = "test-google-client-id.apps.googleusercontent.com"
    app = create_app(
        repo=InMemoryMemoryRepository(initial_sources=default_sources()),
        google_auth_enabled=True,
        google_client_id=client_id,
        auth_secret_key=secret,
        google_verifier=_fake_google_verifier,
    )
    client = TestClient(app)

    # Public routes remain accessible without leaking secret
    health = client.get("/health")
    assert health.status_code == 200
    cfg = client.get("/auth/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"auth_enabled": True, "google_client_id": client_id}
    assert secret not in cfg.text

    # Protected routes reject unauthenticated calls with 401
    for method, path, body in (
        ("GET", "/auth/me", None),
        ("GET", "/memories", None),
        ("GET", "/events", None),
        ("GET", "/quarantine", None),
        ("POST", "/claims/extract", {"raw_text": "Auth uses RS256."}),
        (
            "POST",
            "/memories/query-temporal",
            {
                "world_time": "2026-12-01T00:00:00Z",
                "knowledge_time": "2026-12-01T00:00:00Z",
            },
        ),
    ):
        resp = client.request(method, path, json=body)
        assert resp.status_code == 401, (method, path, resp.status_code)

    # Bad Google credentials are rejected
    assert client.post("/auth/google", json={"credential": "bad-token"}).status_code == 401
    assert client.post("/auth/google", json={"credential": "unverified-email-token"}).status_code == 401
    assert client.post("/auth/google", json={"credential": "wrong-issuer-token"}).status_code == 401

    # Valid Google credential issues Bearer session token
    login = client.post("/auth/google", json={"credential": "valid-google-token"})
    assert login.status_code == 200
    session = login.json()
    assert session["token_type"] == "bearer"
    assert session["user"]["email"] == "evaluator@example.com"
    token = session["access_token"]
    assert secret not in login.text

    # Authenticated requests succeed
    headers = {"Authorization": f"Bearer {token}"}
    me_auth = client.get("/auth/me", headers=headers)
    assert me_auth.status_code == 200
    assert me_auth.json()["auth_enabled"] is True
    assert me_auth.json()["user"]["sub"] == "google-user-123"
    assert client.get("/memories", headers=headers).status_code == 200
    assert client.get("/events", headers=headers).status_code == 200
    assert client.get("/quarantine", headers=headers).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 200

    # Tampered token rejected
    bad_headers = {"Authorization": f"Bearer {token}tampered"}
    bad_resp = client.get("/memories", headers=bad_headers)
    assert bad_resp.status_code == 401
    assert secret not in bad_resp.text


def test_auth_missing_configuration_fails_closed_with_503() -> None:
    app = create_app(
        repo=InMemoryMemoryRepository(initial_sources=default_sources()),
        google_auth_enabled=True,
        google_client_id="",
        auth_secret_key="",
    )
    client = TestClient(app)

    login = client.post("/auth/google", json={"credential": "valid-google-token"})
    assert login.status_code == 503

    fake_jwt = jwt.encode(
        {
            "sub": "1",
            "email": "a@b.com",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        },
        "other-secret-at-least-32-bytes-long-0000",
        algorithm="HS256",
    )
    mem_resp = client.get("/memories", headers={"Authorization": f"Bearer {fake_jwt}"})
    assert mem_resp.status_code == 503


def test_expired_session_token_rejected() -> None:
    user = AuthUser(sub="123", email="a@example.com")
    secret = "secret-key-for-expiry-test-32-bytes-minimum"
    expired_token = jwt.encode(
        {
            "sub": user.sub,
            "email": user.email,
            "iat": int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()),
            "exp": int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(Exception, match="expired"):
        verify_session_token(expired_token, secret)

    valid_token = create_session_token(user, secret, ttl_seconds=120)
    assert verify_session_token(valid_token, secret).email == "a@example.com"

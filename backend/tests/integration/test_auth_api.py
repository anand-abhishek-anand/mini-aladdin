"""Authentication: registration, login, JWT validation, refresh rotation, logout."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tokens import create_access_token
from app.models import AuditLog, RefreshToken, User
from app.models.enums import UserRole
from tests.auth_helpers import PASSWORD, login, signup

ME = "/api/v1/auth/me"


def error_code(response: object) -> str:
    return response.json()["error"]["code"]  # type: ignore[attr-defined, no-any-return]


# --- registration -----------------------------------------------------------------------------


def test_register_normalises_email_and_hides_hash(client: TestClient, db_session: Session) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "  Asha.Rao@Example.COM ", "password": PASSWORD, "full_name": "Asha Rao"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "asha.rao@example.com" and body["role"] == "USER"
    assert "password" not in str(body)
    stored = db_session.scalar(select(User).where(User.email == "asha.rao@example.com"))
    assert stored is not None and stored.password_hash.startswith("$argon2id$")


def test_duplicate_email_is_conflict_case_insensitively(client: TestClient) -> None:
    signup(client, "dup@example.com")
    again = client.post(
        "/api/v1/auth/register",
        json={"email": "DUP@example.com", "password": PASSWORD, "full_name": "Dup"},
    )
    assert again.status_code == 409 and error_code(again) == "EMAIL_TAKEN"


def test_password_policy(client: TestClient) -> None:
    def attempt(password: str, email: str = "p@example.com") -> object:
        return client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password, "full_name": "P"},
        )

    assert error_code(attempt("short")) == "WEAK_PASSWORD"
    assert error_code(attempt("aaaaaaaaaaaaaa")) == "WEAK_PASSWORD"  # repetitive
    assert (
        error_code(attempt("longenough@example.com", "longenough@example.com")) == "WEAK_PASSWORD"
    )
    assert attempt("x" * 129).status_code == 422  # type: ignore[attr-defined]
    assert error_code(attempt(PASSWORD, "not-an-email")) == "REQUEST_VALIDATION_ERROR"


# --- login ------------------------------------------------------------------------------------


def test_login_returns_token_and_sets_secure_cookie(client: TestClient) -> None:
    signup(client, "cookie@example.com")
    response = client.post(
        "/api/v1/auth/login", json={"email": "cookie@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 15 * 60
    assert "refresh" not in body  # the refresh token never appears in JSON
    cookie = response.headers["set-cookie"].lower()
    assert "ma_refresh=" in cookie and "httponly" in cookie
    assert "samesite=strict" in cookie and "path=/api/v1/auth" in cookie
    assert response.headers["cache-control"] == "no-store"


def test_failed_logins_look_identical_and_are_audited(
    client: TestClient, db_session: Session
) -> None:
    signup(client, "real@example.com")
    wrong_password = client.post(
        "/api/v1/auth/login", json={"email": "real@example.com", "password": "nope-nope-nope"}
    )
    unknown_user = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"}
    )
    for response in (wrong_password, unknown_user):
        assert response.status_code == 401
        assert response.json()["error"]["message"] == "Invalid email or password"
        assert error_code(response) == "INVALID_CREDENTIALS"
    reasons = db_session.scalars(
        select(AuditLog.details["reason"].astext).where(AuditLog.action == "auth.login_failed")
    ).all()
    assert sorted(reasons) == ["bad_password", "unknown_email"]


def test_inactive_user_cannot_log_in_or_use_old_token(
    client: TestClient, db_session: Session
) -> None:
    headers = signup(client, "gone@example.com")
    user = db_session.scalar(select(User).where(User.email == "gone@example.com"))
    assert user is not None
    user.is_active = False
    db_session.flush()
    assert client.get(ME, headers=headers).status_code == 401
    response = client.post(
        "/api/v1/auth/login", json={"email": "gone@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401


# --- access tokens ----------------------------------------------------------------------------


def test_me_requires_a_valid_token(client: TestClient) -> None:
    headers = signup(client, "me@example.com")
    assert client.get(ME, headers=headers).json()["email"] == "me@example.com"

    missing = client.get(ME)
    assert missing.status_code == 401 and missing.headers["www-authenticate"] == "Bearer"

    token = headers["Authorization"].split()[1]
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    bad = client.get(ME, headers={"Authorization": f"Bearer {tampered}"})
    assert bad.status_code == 401 and error_code(bad) == "INVALID_TOKEN"


def test_expired_token_is_rejected(client: TestClient, db_session: Session) -> None:
    signup(client, "old@example.com")
    user = db_session.scalar(select(User).where(User.email == "old@example.com"))
    assert user is not None
    token, _ = create_access_token(
        user.id, user.role, get_settings(), now=datetime.now(UTC) - timedelta(hours=1)
    )
    response = client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401 and error_code(response) == "TOKEN_EXPIRED"


def test_forged_tokens_are_rejected(client: TestClient) -> None:
    signup(client, "forge@example.com")
    claims = {
        "sub": str(uuid.uuid4()),
        "role": "ADMIN",
        "type": "access",
        "iss": "mini-aladdin",
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "jti": "x",
    }
    unsigned = jwt.encode(claims, key=None, algorithm="none")  # the classic "alg: none" attack
    wrong_key = jwt.encode(claims, "attacker-guess-of-the-secret-key-0000", algorithm="HS256")
    for token in (unsigned, wrong_key):
        response = client.get(ME, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401 and error_code(response) == "INVALID_TOKEN"


# --- refresh rotation and logout ----------------------------------------------------------


def test_refresh_rotates_and_detects_reuse(client: TestClient, db_session: Session) -> None:
    signup(client, "rotate@example.com")
    first_cookie = client.cookies.get("ma_refresh")
    assert first_cookie

    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200 and refreshed.json()["access_token"]
    second_cookie = client.cookies.get("ma_refresh")
    assert second_cookie and second_cookie != first_cookie

    # An attacker replays the stolen first cookie: the whole session family is revoked...
    client.cookies.clear()
    client.cookies.set("ma_refresh", first_cookie, path="/api/v1/auth")
    reuse = client.post("/api/v1/auth/refresh")
    assert reuse.status_code == 401 and error_code(reuse) == "REFRESH_TOKEN_REUSED"
    # ...so the legitimate user's current cookie no longer works either.
    client.cookies.clear()
    client.cookies.set("ma_refresh", second_cookie, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    active = db_session.scalars(select(RefreshToken).where(RefreshToken.revoked_at.is_(None)))
    assert list(active) == []


def test_logout_revokes_refresh(client: TestClient) -> None:
    signup(client, "bye@example.com")
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert "ma_refresh" not in client.cookies
    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 401 and error_code(response) == "NO_REFRESH_TOKEN"
    assert client.post("/api/v1/auth/logout").status_code == 204  # idempotent


def test_refresh_without_cookie(client: TestClient) -> None:
    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 401 and error_code(response) == "NO_REFRESH_TOKEN"
    client.cookies.set("ma_refresh", "made-up", path="/api/v1/auth")
    assert error_code(client.post("/api/v1/auth/refresh")) == "INVALID_REFRESH_TOKEN"


# --- authorization ------------------------------------------------------------------------------


def test_protected_and_public_routes(client: TestClient) -> None:
    assert client.get("/api/v1/health/live").status_code == 200
    assert client.get("/api/v1/instruments").status_code == 401
    assert client.get("/api/v1/portfolios").status_code == 401


def test_sync_all_needs_admin(client: TestClient, db_session: Session) -> None:
    headers = signup(client, "plain@example.com")
    response = client.post("/api/v1/market-data/sync-all", headers=headers)
    assert response.status_code == 403 and error_code(response) == "ADMIN_REQUIRED"

    user = db_session.scalar(select(User).where(User.email == "plain@example.com"))
    assert user is not None
    user.role = UserRole.ADMIN
    db_session.flush()
    admin_headers = login(client, "plain@example.com")
    # Admin passes authorization; without REDIS_URL the queue is then reported unavailable.
    assert client.post("/api/v1/market-data/sync-all", headers=admin_headers).status_code != 403


# --- account ----------------------------------------------------------------------------------

NEW_PASSWORD = "a different long passphrase"


def change(client: TestClient, headers: dict[str, str], current: str, new: str) -> Any:
    return client.post(
        "/api/v1/auth/password",
        json={"current_password": current, "new_password": new},
        headers=headers,
    )


def test_rename(client: TestClient) -> None:
    headers = signup(client, "name@example.com")
    renamed = client.patch(ME, json={"full_name": "  Asha Rao "}, headers=headers)
    assert renamed.status_code == 200 and renamed.json()["full_name"] == "Asha Rao"
    assert client.get(ME, headers=headers).json()["full_name"] == "Asha Rao"
    assert client.patch(ME, json={"full_name": "   "}, headers=headers).status_code == 422
    assert client.patch(ME, json={"full_name": "X"}).status_code == 401


def test_password_change_ends_other_sessions_and_keeps_this_one(client: TestClient) -> None:
    headers = signup(client, "change@example.com")
    other_browser = client.cookies["ma_refresh"]
    login(client, "change@example.com")

    changed = change(client, headers, PASSWORD, NEW_PASSWORD)
    assert changed.status_code == 200 and changed.json()["access_token"]
    assert client.post("/api/v1/auth/refresh").status_code == 200  # this browser goes on

    client.cookies.clear()
    client.cookies.set("ma_refresh", other_browser, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    client.cookies.clear()
    old = {"email": "change@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/login", json=old).status_code == 401
    login(client, "change@example.com", NEW_PASSWORD)


def test_password_change_is_refused(client: TestClient, db_session: Session) -> None:
    headers = signup(client, "refuse@example.com")
    wrong = change(client, headers, "not the password", NEW_PASSWORD)
    assert wrong.status_code == 422 and error_code(wrong) == "WRONG_PASSWORD"
    assert error_code(change(client, headers, PASSWORD, "short")) == "WEAK_PASSWORD"
    assert error_code(change(client, headers, PASSWORD, PASSWORD)) == "WEAK_PASSWORD"
    login(client, "refuse@example.com")  # nothing changed
    actions = db_session.scalars(select(AuditLog.action)).all()
    assert actions.count("auth.password_change_failed") == 1
    assert "auth.password_change" not in actions


def test_logout_everywhere_ends_only_my_sessions(client: TestClient) -> None:
    signup(client, "neighbour@example.com")
    neighbour = client.cookies["ma_refresh"]
    headers = signup(client, "all@example.com")
    mine = client.cookies["ma_refresh"]
    assert client.post("/api/v1/auth/logout-all", headers=headers).status_code == 204
    for cookie, expected in ((mine, 401), (neighbour, 200)):
        client.cookies.clear()
        client.cookies.set("ma_refresh", cookie, path="/api/v1/auth")
        assert client.post("/api/v1/auth/refresh").status_code == expected

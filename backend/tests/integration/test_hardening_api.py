"""What a stranger on an open site must not be able to do."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.main import create_app
from app.services.auth_service import AuthService
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import PASSWORD, login, signup

LOGIN = "/api/v1/auth/login"


@pytest.fixture
def asha(client: TestClient, db_session: Session) -> dict[str, str]:
    seed_reference_data(db_session)
    return signup(client, "asha@example.com")


def test_guessing_a_password_stops_before_the_password_is_checked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    signup(client, "victim@example.com")
    guess = {"email": "victim@example.com", "password": "wrong guess"}
    codes = [client.post(LOGIN, json=guess).status_code for _ in range(9)]
    assert codes == [401] * 9  # signing up used the first of the ten attempts
    # From here on even the right password is refused, and the slow hash is never computed.
    monkeypatch.setattr(AuthService, "login", lambda *_: pytest.fail("the password was checked"))
    # Writing the address differently does not give new attempts.
    for email in ("victim@example.com", " Victim@Example.com "):
        refused = client.post(LOGIN, json={"email": email, "password": PASSWORD})
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "RATE_LIMITED"
        assert 0 < int(refused.headers["Retry-After"]) <= 900


def test_one_victim_does_not_block_other_accounts(client: TestClient) -> None:
    signup(client, "victim@example.com")
    signup(client, "other@example.com")
    for _ in range(11):
        client.post(LOGIN, json={"email": "victim@example.com", "password": "wrong guess"})
    assert login(client, "other@example.com")


def test_accounts_cannot_be_mass_produced(client: TestClient) -> None:
    def register(i: int) -> int:
        body = {"email": f"bot{i}@example.com", "password": PASSWORD, "full_name": "Bot"}
        return client.post("/api/v1/auth/register", json=body).status_code

    assert [register(i) for i in range(11)] == [201] * 10 + [429]


def test_calculations_are_limited_per_person(client: TestClient, asha: dict[str, str]) -> None:
    portfolio = client.post("/api/v1/portfolios", json={"name": "A"}, headers=asha).json()["id"]
    url = f"/api/v1/portfolios/{portfolio}/risk/var"
    codes = [client.post(url, json={}, headers=asha).status_code for _ in range(31)]
    assert 429 not in codes[:30] and codes[30] == 429
    assert client.get("/api/v1/portfolios", headers=asha).status_code == 200  # reading still works


def test_only_an_admin_may_add_to_the_shared_instrument_list(
    client: TestClient, asha: dict[str, str]
) -> None:
    body = {"symbol": "FAKE.NS", "name": "Free money", "sector": "Banks"}
    refused = client.post("/api/v1/instruments", json=body, headers=asha)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "ADMIN_REQUIRED"


def test_the_number_of_portfolios_is_limited(
    client: TestClient, asha: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_portfolios_per_user", 1)
    assert client.post("/api/v1/portfolios", json={"name": "1"}, headers=asha).status_code == 201
    refused = client.post("/api/v1/portfolios", json={"name": "2"}, headers=asha)
    assert refused.json()["error"]["code"] == "TOO_MANY_PORTFOLIOS"


def test_api_answers_are_never_cached_or_shown_as_pages(
    client: TestClient, asha: dict[str, str]
) -> None:
    headers = client.get("/api/v1/portfolios", headers=asha).headers
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in headers["Content-Security-Policy"]


@pytest.fixture
def production() -> Iterator[TestClient]:
    settings = get_settings().model_copy(
        update={"environment": Environment.PRODUCTION, "redis_url": None}
    )
    with TestClient(create_app(settings)) as client:
        yield client


def test_production_does_not_publish_the_api_description(
    production: TestClient, client: TestClient, db_session: Session
) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert production.get(path).status_code == 404
        assert client.get(path).status_code == 200  # useful while developing

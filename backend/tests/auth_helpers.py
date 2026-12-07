"""Sign users up and in through the real endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

PASSWORD = "correct horse battery staple"


def signup(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    """Register + log in; return the Authorization header for that user."""
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": email.split("@")[0].title()},
    )
    assert response.status_code == 201, response.text
    return login(client, email, password)


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}

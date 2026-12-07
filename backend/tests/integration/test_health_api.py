from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db
from app.core.errors import InsufficientDataError
from app.main import create_app


def test_liveness(client: TestClient) -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "Mini-Aladdin"
    assert len(response.headers["X-Request-ID"]) >= 8


def test_incoming_request_id_is_propagated(client: TestClient) -> None:
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "trace-12345678"})
    assert response.headers["X-Request-ID"] == "trace-12345678"


def test_readiness_reports_database_and_migration(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"]["status"] == "up"
    assert body["database"]["migration_revision"]  # a revision is applied


class _BrokenSession:
    def execute(self, *_: object, **__: object) -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def rollback(self) -> None:
        pass


def test_readiness_returns_503_when_database_is_down() -> None:
    app = create_app()

    def broken_db() -> Iterator[_BrokenSession]:
        yield _BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    with TestClient(app) as client:
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["database"] == {
        "status": "down",
        "latency_ms": None,
        "migration_revision": None,
        "error": "OperationalError",  # class name only; no connection details leaked
    }


def test_unknown_route_uses_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_unhandled_exception_returns_generic_500_without_internals() -> None:
    app = create_app()

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert "secret" not in response.text


def test_domain_and_validation_errors_use_envelope() -> None:
    app = create_app()

    @app.get("/needs-history")
    def needs_history(days: int) -> None:
        raise InsufficientDataError(
            "Need at least 60 observations", details={"available": days, "required": 60}
        )

    with TestClient(app) as client:
        domain = client.get("/needs-history", params={"days": 12})
        invalid = client.get("/needs-history", params={"days": "twelve"})

    assert domain.status_code == 422
    assert domain.json()["error"]["code"] == "INSUFFICIENT_DATA"
    assert domain.json()["error"]["details"] == {"available": 12, "required": 60}

    assert invalid.status_code == 422
    error = invalid.json()["error"]
    assert error["code"] == "REQUEST_VALIDATION_ERROR"
    assert error["details"]["errors"][0]["loc"] == ["query", "days"]


def test_openapi_schema_is_served(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "/api/v1/health/live" in schema["paths"]
    assert client.get("/docs").status_code == 200


def test_cors_allows_configured_frontend_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/health/live",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/health/live",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in response.headers

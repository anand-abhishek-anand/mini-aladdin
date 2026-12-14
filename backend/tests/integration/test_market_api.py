"""Market-data API tests: real FastAPI + real PostgreSQL, fake provider, fixed clock."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError as BrokerError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_market_service
from app.core.cache import InMemoryCache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import DomainValidationError
from app.engines.market_data.calendar import weekdays_between
from app.main import create_app
from app.models import AuditLog, DailyPrice
from app.models.enums import SyncTrigger, UserRole
from app.providers.base import ProviderUnavailableError, SymbolNotFoundError
from app.providers.demo_provider import DemoProvider
from app.providers.registry import ProviderRegistry
from app.services.instrument_service import register_instrument
from app.services.market_data_service import MarketDataService
from app.services.reference_data import seed_reference_data
from tests.conftest import use_own_limits
from tests.factories import make_user
from tests.market_helpers import FIXED_NOW, FakeProvider, bars

TODAY = date(2026, 12, 8)
DAYS = weekdays_between(date(2026, 11, 2), TODAY)  # 27 weekdays


def ramp(n: int, start: float = 1000.0) -> list[float]:
    return [start + i for i in range(n)]


@pytest.fixture
def fake() -> FakeProvider:
    provider = FakeProvider()
    provider.frame = bars(DAYS, ramp(len(DAYS)))
    return provider


@pytest.fixture
def cache() -> InMemoryCache:
    return InMemoryCache()


@pytest.fixture
def settings_override() -> dict[str, Any]:
    return {}


@pytest.fixture
def market(
    db_session: Session, fake: FakeProvider, cache: InMemoryCache, settings_override: dict[str, Any]
) -> MarketDataService:
    seed_reference_data(db_session)
    settings = get_settings().model_copy(update={"redis_url": None, **settings_override})
    return MarketDataService(
        db_session,
        registry=ProviderRegistry([fake, DemoProvider()], default="fake"),
        cache=cache,
        settings=settings,
        now=lambda: FIXED_NOW,
        sleep=lambda _: None,
    )


@pytest.fixture
def api(db_session: Session, market: MarketDataService) -> Iterator[TestClient]:
    app = create_app()
    use_own_limits(app)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_market_service] = lambda: market
    app.dependency_overrides[get_settings] = lambda: market.settings
    # Market data needs a signed-in user; these tests are about market data, not auth, so an
    # ADMIN is injected directly (auth itself is tested in test_auth_api.py).
    admin = make_user(market.session, email="admin@example.com")
    admin.role = UserRole.ADMIN
    app.dependency_overrides[get_current_user] = lambda: admin
    with TestClient(app) as client:
        yield client


def sync(api: TestClient, symbol: str, **body: Any) -> Any:
    return api.post(f"/api/v1/instruments/{symbol}/sync", json=body or None)


# --- search & lookup ----------------------------------------------------------------------


def test_search_ranks_exact_symbol_first(api: TestClient) -> None:
    body = api.get("/api/v1/instruments", params={"q": "reliance"}).json()
    symbols = [item["symbol"] for item in body["items"]]
    assert symbols[:2] == ["RELIANCE.BO", "RELIANCE.NS"]
    assert body["total"] == 2 and body["source"] == "fake"


def test_search_by_company_name_and_filters(api: TestClient) -> None:
    body = api.get("/api/v1/instruments", params={"q": "bank", "exchange": "BSE"}).json()
    # Name match: "State Bank of India" contains "bank" too.
    assert [i["symbol"] for i in body["items"]] == ["HDFCBANK.BO", "SBIN.BO"]
    indices = api.get("/api/v1/instruments", params={"instrument_type": "INDEX"}).json()
    assert indices["total"] == 4


def test_search_treats_wildcards_literally(api: TestClient) -> None:
    assert api.get("/api/v1/instruments", params={"q": "%"}).json()["total"] == 0


def test_unknown_instrument_404(api: TestClient) -> None:
    response = api.get("/api/v1/instruments/NOPE.NS")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INSTRUMENT_NOT_FOUND"


def test_index_symbol_with_caret_via_url_encoding(api: TestClient) -> None:
    response = api.get("/api/v1/instruments/%5ENSEI")
    assert response.status_code == 200 and response.json()["instrument_type"] == "INDEX"


# --- sync: happy path, idempotency, updates ------------------------------------------------


def test_sync_stores_bars_and_resync_is_idempotent(api: TestClient, db_session: Session) -> None:
    first = sync(api, "TCS.NS").json()
    assert first["status"] == "SUCCEEDED"
    assert first["rows_inserted"] == len(DAYS) and first["rows_rejected"] == 0

    second = sync(api, "TCS.NS", start="2026-11-02").json()
    assert (second["rows_inserted"], second["rows_updated"]) == (0, 0)

    stored = db_session.scalar(select(func.count()).select_from(DailyPrice))
    assert stored == len(DAYS)


def test_resync_updates_only_changed_bars(api: TestClient, fake: FakeProvider) -> None:
    sync(api, "TCS.NS")
    assert fake.frame is not None
    fake.frame.loc[len(DAYS) - 1, "close"] = 1100.0  # provider revised the last bar
    result = sync(api, "TCS.NS", start="2026-11-02").json()
    assert (result["rows_inserted"], result["rows_updated"]) == (0, 1)


def test_default_range_full_history_then_incremental_overlap(
    api: TestClient, fake: FakeProvider
) -> None:
    sync(api, "TCS.NS")
    _, start, end = fake.calls[-1]
    assert end == TODAY and start == TODAY - timedelta(days=365 * 5)
    sync(api, "TCS.NS")
    _, start, _ = fake.calls[-1]
    assert start == TODAY - timedelta(days=7)  # last stored bar minus overlap


def test_demo_sync_is_labelled_synthetic(api: TestClient) -> None:
    result = sync(api, "INFY.NS", provider="demo", start="2026-06-01").json()
    assert result["provider"] == "demo" and result["rows_inserted"] > 100
    prices = api.get("/api/v1/instruments/INFY.NS/prices", params={"source": "demo"}).json()
    assert prices["is_synthetic"] is True
    assert "SYNTHETIC" in prices["disclaimer"]
    # The default (real) source has nothing: synthetic data is never substituted silently.
    real = api.get("/api/v1/instruments/INFY.NS/prices").json()
    assert real["count"] == 0 and real["is_synthetic"] is False
    assert real["freshness"]["status"] == "NO_DATA"


def test_sync_writes_audit_log(api: TestClient, db_session: Session) -> None:
    sync(api, "TCS.NS")
    log = db_session.scalars(select(AuditLog).where(AuditLog.action == "market_data.sync")).one()
    assert log.entity_id == "TCS.NS" and log.details["inserted"] == len(DAYS)


# --- sync: failures -------------------------------------------------------------------------


def test_provider_outage_keeps_existing_data_and_records_failure(
    api: TestClient, fake: FakeProvider, db_session: Session
) -> None:
    sync(api, "TCS.NS")
    fake.error = ProviderUnavailableError("timeout", provider="fake", symbol="TCS.NS")

    response = sync(api, "TCS.NS")
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "PROVIDER_UNAVAILABLE"
    assert error["details"]["previous_data_kept"] is True

    assert db_session.scalar(select(func.count()).select_from(DailyPrice)) == len(DAYS)
    runs = api.get("/api/v1/market-data/sync-runs", params={"symbol": "TCS.NS"}).json()
    assert [r["status"] for r in runs] == ["FAILED", "SUCCEEDED"]
    assert runs[0]["error_code"] == "PROVIDER_UNAVAILABLE"


def test_symbol_unknown_to_provider_is_422(api: TestClient, fake: FakeProvider) -> None:
    fake.error = SymbolNotFoundError("gone", provider="fake", symbol="TCS.NS")
    response = sync(api, "TCS.NS")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SYMBOL_NOT_FOUND"


def test_all_rows_rejected_fails_the_run(api: TestClient, fake: FakeProvider) -> None:
    assert fake.frame is not None
    fake.frame["close"] = float("nan")
    response = sync(api, "TCS.NS")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "ALL_ROWS_REJECTED"
    runs = api.get("/api/v1/market-data/sync-runs").json()
    assert runs[0]["status"] == "FAILED" and runs[0]["rows_rejected"] == len(DAYS)


def test_bad_rows_rejected_good_rows_stored(api: TestClient, fake: FakeProvider) -> None:
    assert fake.frame is not None
    fake.frame.loc[len(DAYS) - 1, "close"] = float("nan")  # incomplete latest bar
    result = sync(api, "TCS.NS").json()
    assert result["rows_inserted"] == len(DAYS) - 1 and result["rows_rejected"] == 1
    assert result["issues"]["counts_by_code"] == {"MISSING_VALUES": 1}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"start": "2026-12-08", "end": "2026-12-01"}, "REQUEST_VALIDATION_ERROR"),
        ({"end": "2026-12-31"}, "DOMAIN_VALIDATION_ERROR"),  # future
        ({"provider": "bloomberg"}, "UNKNOWN_PROVIDER"),
    ],
)
def test_invalid_sync_requests(api: TestClient, body: dict[str, str], code: str) -> None:
    response = sync(api, "TCS.NS", **body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


# --- reads: prices, cache, data status ------------------------------------------------------


def test_price_history_filters_and_caches(api: TestClient, cache: InMemoryCache) -> None:
    sync(api, "TCS.NS")
    params = {"start": "2026-12-01", "end": "2026-12-08"}
    first = api.get("/api/v1/instruments/TCS.NS/prices", params=params).json()
    assert first["count"] == 6 and first["served_from_cache"] is False
    assert first["bars"][0]["trade_date"] == "2026-12-01"
    assert first["freshness"]["status"] == "FRESH"

    second = api.get("/api/v1/instruments/TCS.NS/prices", params=params).json()
    assert second["served_from_cache"] is True and second["bars"] == first["bars"]

    sync(api, "TCS.NS")  # bumps the cache version
    third = api.get("/api/v1/instruments/TCS.NS/prices", params=params).json()
    assert third["served_from_cache"] is False


def test_price_history_rejects_inverted_range(api: TestClient) -> None:
    response = api.get(
        "/api/v1/instruments/TCS.NS/prices", params={"start": "2026-12-08", "end": "2026-12-01"}
    )
    assert response.status_code == 422


def test_data_status_uses_benchmark_calendar(api: TestClient, fake: FakeProvider) -> None:
    sync(api, "^NSEI")  # NIFTY 50 defines the trading days
    assert fake.frame is not None
    fake.frame = fake.frame.drop(index=[10, 11]).reset_index(drop=True)  # stock missing 2 days
    sync(api, "TCS.NS")

    status = api.get("/api/v1/instruments/TCS.NS/data-status").json()
    assert status["freshness"]["status"] == "FRESH"
    assert status["quality"]["calendar_source"] == "benchmark"
    assert status["quality"]["missing_dates_count"] == 2
    assert status["coverage"][0]["bar_count"] == len(DAYS) - 2
    assert status["recent_runs"][0]["status"] == "SUCCEEDED"


def test_providers_and_benchmarks(api: TestClient) -> None:
    providers = {p["name"]: p for p in api.get("/api/v1/market-data/providers").json()}
    assert providers["fake"]["is_default"] and providers["demo"]["is_synthetic"]
    benchmarks = {b["code"]: b["symbol"] for b in api.get("/api/v1/market-data/benchmarks").json()}
    assert benchmarks == {
        "NIFTY50": "^NSEI",
        "NIFTY100": "^CNX100",
        "NIFTYBANK": "^NSEBANK",
        "SENSEX": "^BSESN",
    }


# --- background bulk sync -------------------------------------------------------------------


def test_sync_all_without_redis_is_503(api: TestClient) -> None:
    response = api.post("/api/v1/market-data/sync-all")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "QUEUE_UNAVAILABLE"


@pytest.mark.parametrize("settings_override", [{"redis_url": "redis://127.0.0.1:6399/0"}])
def test_sync_all_queues_job(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.tasks import market_tasks

    sent: dict[str, Any] = {}

    def fake_apply_async(**kwargs: Any) -> SimpleNamespace:
        sent.update(kwargs)
        return SimpleNamespace(id="job-123")

    monkeypatch.setattr(market_tasks.sync_all_task, "apply_async", fake_apply_async)
    response = api.post("/api/v1/market-data/sync-all", params={"provider": "demo"})
    assert response.status_code == 202 and response.json()["task_id"] == "job-123"
    # A user pressing the button is a MANUAL run; only beat's argument-less call is SCHEDULED.
    assert sent["kwargs"] == {"provider": "demo", "trigger": "MANUAL"}


@pytest.mark.parametrize("settings_override", [{"redis_url": "redis://127.0.0.1:6399/0"}])
def test_sync_all_broker_down_is_503(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.tasks import market_tasks

    def broken(**_: Any) -> None:
        raise BrokerError("connection refused")

    monkeypatch.setattr(market_tasks.sync_all_task, "apply_async", broken)
    assert api.post("/api/v1/market-data/sync-all").status_code == 503


def test_bulk_sync_continues_past_failures(market: MarketDataService, fake: FakeProvider) -> None:
    frame = fake.frame

    def per_symbol(symbol: str, start: date, end: date) -> pd.DataFrame:
        if symbol == "WIPRO.NS":
            raise ProviderUnavailableError("down", provider="fake", symbol=symbol)
        assert frame is not None
        return frame

    fake.on_fetch = per_symbol
    summary = market.sync_all(trigger=SyncTrigger.SCHEDULED)
    assert summary.attempted == 59 and summary.failed == 1
    assert summary.failures == {"WIPRO.NS": "PROVIDER_UNAVAILABLE"}
    assert fake.calls[0][0].startswith("^")  # indices first (calendar source)


# --- registration ---------------------------------------------------------------------------


def test_register_new_symbol_verifies_and_syncs(api: TestClient) -> None:
    response = api.post(
        "/api/v1/instruments",
        json={"symbol": "irctc.ns", "name": "IRCTC Ltd", "sector": "Consumer Services"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["symbol"] == "IRCTC.NS" and body["exchange"] == "NSE"
    assert api.get("/api/v1/instruments/IRCTC.NS/prices").json()["count"] == len(DAYS)


def test_register_rejects_duplicates_and_bad_symbols(api: TestClient, fake: FakeProvider) -> None:
    assert (
        api.post("/api/v1/instruments", json={"symbol": "TCS.NS", "name": "x"}).status_code == 409
    )
    bad = api.post("/api/v1/instruments", json={"symbol": "AAPL", "name": "Apple"})
    assert bad.json()["error"]["code"] == "INVALID_SYMBOL"
    fake.error = SymbolNotFoundError("gone", provider="fake", symbol="ZZZ.NS")
    missing = api.post("/api/v1/instruments", json={"symbol": "ZZZ.NS", "name": "Z"})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "SYMBOL_NOT_FOUND"


def test_register_refuses_synthetic_provider(
    db_session: Session, market: MarketDataService
) -> None:
    market.registry = ProviderRegistry([DemoProvider()], default="demo")
    with pytest.raises(DomainValidationError) as info:
        register_instrument(
            db_session,
            market,
            symbol="IRCTC.NS",
            name="IRCTC",
            sector=None,
            industry=None,
            sync_history=False,
        )
    assert info.value.code == "REAL_PROVIDER_REQUIRED"

"""ML service + API: training is validated walk-forward, logged and versioned in MLflow, deployed
only when it beats the baseline, forecasts are stored and served, and access is enforced.

MLflow runs against a local SQLite store in a temp folder (no server needed)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.ml.features import FEATURES
from app.ml.tracking import CHAMPION, Tracker
from app.models import AuditLog, DailyPrice, Instrument, MLModel, MLPrediction, User
from app.models.enums import MLModelStatus, UserRole
from app.services.ml_service import MLService
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup

STOCKS = ["RELIANCE.NS", "TCS.NS", "INFY.NS", "HDFCBANK.NS", "ITC.NS", "SBIN.NS"]
DUPLICATE = "RELIANCE.BO"  # same company as RELIANCE.NS: must be counted once
DAYS = 520


def spiky_market(seed: int = 11) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Stocks with short, sharp volatility bursts. Bursts fade within days, so a model that
    learns 'bursts revert' beats EWMA/last-month volatility; returns stay unpredictable."""
    rng = np.random.default_rng(seed)
    calendar = pd.bdate_range("2024-01-01", periods=DAYS)
    mkt = rng.normal(0.0003, 0.01, DAYS)
    prices, volumes = {}, {}
    for i, symbol in enumerate(STOCKS):
        scale = np.ones(DAYS)
        for start in rng.choice(DAYS - 5, size=DAYS // 40, replace=False):
            scale[start : start + 5] = 4.0
        r = (0.5 + 0.2 * i) * mkt + rng.normal(0, 0.008 + 0.004 * i, DAYS) * scale
        prices[symbol] = 100 * np.exp(np.cumsum(r))
        volumes[symbol] = rng.integers(500_000, 2_000_000, DAYS).astype(float)
    market = pd.Series(20000 * np.exp(np.cumsum(mkt)), index=calendar)
    return pd.DataFrame(prices, index=calendar), pd.DataFrame(volumes, index=calendar), market


def store(session: Session, symbol: str, series: pd.Series, volume: pd.Series | None) -> None:
    instrument = session.scalar(select(Instrument).where(Instrument.symbol == symbol))
    assert instrument is not None
    rows = []
    for day, value in series.items():
        price = Decimal(str(round(float(value), 4)))
        rows.append(
            {
                "instrument_id": instrument.id,
                "trade_date": pd.Timestamp(day).date(),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "adj_close": price,
                "volume": int(volume[day]) if volume is not None else None,
                "source": "yfinance",
                "is_synthetic": False,
            }
        )
    session.execute(insert(DailyPrice), rows)


@pytest.fixture
def ml_market(db_session: Session) -> Session:
    seed_reference_data(db_session)
    prices, volumes, market = spiky_market()
    store(db_session, "^NSEI", market, None)
    for symbol in STOCKS:
        store(db_session, symbol, prices[symbol], volumes[symbol])
    store(db_session, DUPLICATE, prices["RELIANCE.NS"], volumes["RELIANCE.NS"])
    db_session.flush()
    return db_session


@pytest.fixture(scope="module")
def mlflow_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("mlflow")


@pytest.fixture
def settings(mlflow_dir: Path) -> Settings:
    return get_settings().model_copy(
        update={
            "mlflow_tracking_uri": f"sqlite:///{(mlflow_dir / 'mlflow.db').as_posix()}",
            "ml_min_train_days": 120,
            "ml_test_days": 40,
            "ml_price_source": "yfinance",
        }
    )


@pytest.fixture
def tracker(settings: Settings, mlflow_dir: Path) -> Tracker:
    return Tracker(settings.mlflow_tracking_uri, artifact_root=str(mlflow_dir / "artifacts"))


@pytest.fixture
def trained(ml_market: Session, settings: Settings, tracker: Tracker) -> list:  # type: ignore[type-arg]
    admin = User(email="ml-admin@example.com", password_hash="x", full_name="ML Admin")
    ml_market.add(admin)
    ml_market.flush()
    service = MLService(ml_market, settings, tracker=tracker, user_id=admin.id)
    return service.train(["outperform", "volatility"])


def test_training_deploys_only_models_that_beat_their_baseline(
    ml_market: Session,
    trained: list,
    tracker: Tracker,  # type: ignore[type-arg]
) -> None:
    by_task = {o.task: o for o in trained}
    vol, out = by_task["volatility"], by_task["outperform"]
    # Bursty volatility is learnable; 5-day relative returns of random walks are not.
    assert vol.beats_baseline and vol.status == "DEPLOYED"
    assert vol.model_score < vol.baseline_score
    assert not out.beats_baseline and out.status == "TRAINED"
    assert out.model_score >= out.baseline_score

    for outcome in trained:
        row = ml_market.get(MLModel, outcome.model_id)
        assert row is not None
        assert row.features == list(FEATURES)
        metrics = row.metrics
        assert metrics["beats_baseline"] == outcome.beats_baseline
        assert metrics["data"]["stocks"] == len(STOCKS)
        assert list(metrics["data"]["excluded"]) == [DUPLICATE]
        assert metrics["validation"]["purge_days"] in (5, 20)
        folds = metrics["folds"]
        assert len(folds) >= 2
        for f in folds:  # every fold's training ends before its test block
            assert f["train_end"] < f["test_start"]
        for name, cand in metrics["candidates"].items():
            assert len(cand["folds"]) == len(folds), name
        # MLflow: a run with the fold metrics, and a registered version of the chosen model.
        run = tracker.client.get_run(row.mlflow_run_id)
        assert run.data.params["chosen"] == row.algorithm
        assert row.model_uri is not None and row.model_uri.startswith(f"models:/{row.name}/")

    champion = tracker.client.get_model_version_by_alias("volatility_20d", CHAMPION)
    vol_row = ml_market.get(MLModel, vol.model_id)
    assert vol_row is not None and vol_row.model_uri == f"models:/volatility_20d/{champion.version}"
    with pytest.raises(mlflow.exceptions.MlflowException):
        tracker.client.get_model_version_by_alias("outperform_nifty_5d", CHAMPION)

    # Forecasts only for the deployed model, one per stock (the BSE duplicate excluded).
    counts = dict(
        ml_market.execute(
            select(MLPrediction.model_id, func.count()).group_by(MLPrediction.model_id)
        ).all()
    )
    assert counts == {vol.model_id: len(STOCKS)}
    audit = ml_market.scalars(select(AuditLog).where(AuditLog.action == "ml.train")).all()
    assert {a.details["name"] for a in audit} == {"volatility_20d", "outperform_nifty_5d"}
    assert all(a.user_id is not None for a in audit)


def test_retraining_retires_the_previous_model_and_registry_reload_matches(
    ml_market: Session,
    trained: list,
    settings: Settings,
    tracker: Tracker,  # type: ignore[type-arg]
) -> None:
    first = next(o for o in trained if o.task == "volatility")
    stored = {
        p.instrument_id: p.prediction
        for p in ml_market.scalars(
            select(MLPrediction).where(MLPrediction.model_id == first.model_id)
        )
    }
    service = MLService(ml_market, settings, tracker=tracker)
    # The nightly job reloads the champion from the MLflow registry: same numbers as at training.
    assert service.predict_all() == {"outperform": "no deployed model", "volatility": len(STOCKS)}
    again = {
        p.instrument_id: p.prediction
        for p in ml_market.scalars(
            select(MLPrediction).where(MLPrediction.model_id == first.model_id)
        )
    }
    assert again == pytest.approx(stored)

    (second,) = service.train(["volatility"])
    assert second.version == first.version + 1
    old = ml_market.get(MLModel, first.model_id)
    assert old is not None and old.status is MLModelStatus.RETIRED
    deployed = ml_market.scalars(
        select(MLModel).where(MLModel.status == MLModelStatus.DEPLOYED)
    ).all()
    assert [m.id for m in deployed] == [second.model_id]
    # Same data, same seed: the same validation scores.
    assert second.model_score == pytest.approx(first.model_score)


def test_too_little_history_is_refused(
    db_session: Session, settings: Settings, tracker: Tracker
) -> None:
    seed_reference_data(db_session)
    prices, volumes, market = spiky_market()
    short = slice(0, 200)  # under a year: no complete feature row at all
    store(db_session, "^NSEI", market.iloc[short], None)
    for symbol in STOCKS:
        store(db_session, symbol, prices[symbol].iloc[short], volumes[symbol].iloc[short])
    from app.core.errors import InsufficientDataError

    with pytest.raises(InsufficientDataError) as err:
        MLService(db_session, settings, tracker=tracker).train(["volatility"])
    assert err.value.code == "INSUFFICIENT_HISTORY"


def test_missing_mlflow_is_a_clear_error(db_session: Session, settings: Settings) -> None:
    from app.core.errors import ServiceUnavailableError

    with pytest.raises(ServiceUnavailableError) as err:
        MLService(db_session, settings.model_copy(update={"mlflow_tracking_uri": None})).train(
            ["volatility"]
        )
    assert err.value.code == "MLFLOW_UNAVAILABLE"


# ---------------------------------------------------------------- HTTP API
@pytest.fixture
def user_headers(client: TestClient) -> dict[str, str]:
    return signup(client, "ravi@example.com")


def test_api_serves_forecasts_and_validation_to_any_signed_in_user(
    client: TestClient,
    trained: list,
    user_headers: dict[str, str],  # type: ignore[type-arg]
) -> None:
    assert client.get("/api/v1/ml/predictions/volatility").status_code == 401

    vol = client.get("/api/v1/ml/predictions/volatility", headers=user_headers).json()
    assert vol["deployed"] is True
    assert vol["model"]["status"] == "DEPLOYED"
    assert {r["symbol"] for r in vol["rows"]} == set(STOCKS)
    assert vol["as_of"] == str(pd.bdate_range("2024-01-01", periods=DAYS)[-1].date())
    assert vol["stale"] is False
    for row in vol["rows"]:
        assert 0.01 < row["prediction"] < 3
        assert row["details"]["current_vol_21d"] > 0

    few = client.get(
        "/api/v1/ml/predictions/volatility",
        params={"symbols": ["tcs.ns", "INFY.NS"]},
        headers=user_headers,
    ).json()
    assert [r["symbol"] for r in few["rows"]] == ["INFY.NS", "TCS.NS"]

    out = client.get("/api/v1/ml/predictions/outperform", headers=user_headers).json()
    assert out["deployed"] is False and out["rows"] == []
    assert "baseline" in out["message"]
    assert out["model"]["status"] == "TRAINED"

    detail = client.get(f"/api/v1/ml/models/{vol['model']['id']}", headers=user_headers).json()
    assert {c["name"] for c in detail["candidates"]} == {
        "persistence_21d",
        "ewma",
        "ridge",
        "xgboost",
    }
    assert sum(c["chosen"] for c in detail["candidates"]) == 1
    chosen = next(c for c in detail["candidates"] if c["chosen"])
    assert chosen["passes_deploy_rule"] is True
    assert 2 * chosen["folds_beating_baseline"] > len(detail["folds"])
    assert "more than half" in detail["deploy_rule"]
    assert len(detail["features"]) == len(FEATURES)
    assert detail["limitations"]

    models = client.get("/api/v1/ml/models", params={"task": "outperform"}, headers=user_headers)
    assert [m["name"] for m in models.json()] == ["outperform_nifty_5d"]
    tasks = client.get("/api/v1/ml/tasks", headers=user_headers).json()
    assert {t["key"] for t in tasks} == {"outperform", "volatility"}
    missing = client.get(f"/api/v1/ml/models/{uuid.uuid4()}", headers=user_headers)
    assert missing.status_code == 404


def test_api_explains_forecasts_exactly_and_never_leaks_those_of_a_failed_model(
    client: TestClient,
    ml_market: Session,
    trained: list,  # type: ignore[type-arg]
    user_headers: dict[str, str],
) -> None:
    ids = {o.task: o.model_id for o in trained}
    url = "/api/v1/ml/explanations/volatility/tcs.ns"
    assert client.get(url).status_code == 401
    local = client.get(url, headers=user_headers).json()
    forecasts = client.get("/api/v1/ml/predictions/volatility", headers=user_headers).json()
    shown = next(r["prediction"] for r in forecasts["rows"] if r["symbol"] == "TCS.NS")
    assert local["symbol"] == "TCS.NS" and local["as_of"] == forecasts["as_of"]
    assert local["prediction"] == shown
    # The effects multiply from the base to exactly the forecast shown, by feature and by family.
    for parts in (local["features"], local["groups"]):
        product = local["base_value"] * np.prod([1 + p["effect"] for p in parts])
        assert product == pytest.approx(shown, rel=2e-3)
    assert {f["name"] for f in local["features"]} == set(FEATURES)
    assert all(0 <= f["percentile"] <= 1 for f in local["features"])

    # Overall view: available for both models, the failed one clearly marked.
    vol = client.get(f"/api/v1/ml/models/{ids['volatility']}/explanation", headers=user_headers)
    out = client.get(f"/api/v1/ml/models/{ids['outperform']}/explanation", headers=user_headers)
    assert vol.json()["available"] and vol.json()["message"] is None
    assert sum(f["share"] for f in vol.json()["features"]) == pytest.approx(1)
    assert vol.json()["groups"][0]["key"] == "volatility"
    assert out.json()["available"] and "failed the deploy rule" in out.json()["message"]
    assert out.json()["effect_on"] == "odds of beating NIFTY 50"
    assert 0 < out.json()["base_value"] < 1

    def error(path: str) -> str:
        response = client.get(f"/api/v1/ml/explanations/{path}", headers=user_headers)
        assert response.status_code == 404
        return str(response.json()["error"]["code"])

    assert error("outperform/TCS.NS") == "NO_DEPLOYED_MODEL"
    assert error("volatility/NOPE.NS") == "NO_FORECAST"
    duplicate = client.get(f"/api/v1/ml/explanations/volatility/{DUPLICATE}", headers=user_headers)
    assert "Same company" in duplicate.json()["error"]["message"]

    # Rows and models stored before this milestone say so instead of showing nothing.
    model = ml_market.get(MLModel, ids["volatility"])
    assert model is not None
    model.metrics = {k: v for k, v in model.metrics.items() if k != "explanation"}
    ml_market.execute(update(MLPrediction).values(explanation=None))
    ml_market.flush()
    ml_market.expire_all()
    assert error("volatility/TCS.NS") == "NO_EXPLANATION"
    old = client.get(f"/api/v1/ml/models/{model.id}/explanation", headers=user_headers).json()
    assert old["available"] is False and "retrain" in old["message"]


def test_untrained_task_says_so(client: TestClient, user_headers: dict[str, str]) -> None:
    body = client.get("/api/v1/ml/predictions/volatility", headers=user_headers).json()
    assert body["deployed"] is False and body["model"] is None
    assert "No model has been trained" in body["message"]


def test_training_endpoint_is_admin_only_and_needs_the_queue(
    client: TestClient, db_session: Session, user_headers: dict[str, str]
) -> None:
    denied = client.post("/api/v1/ml/train", json={}, headers=user_headers)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "ADMIN_REQUIRED"

    user = db_session.scalar(select(User).where(User.email == "ravi@example.com"))
    assert user is not None
    user.role = UserRole.ADMIN
    db_session.flush()
    client.app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(  # type: ignore[attr-defined]
        update={"redis_url": None}
    )
    response = client.post("/api/v1/ml/train", json={"tasks": ["volatility"]}, headers=user_headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "QUEUE_UNAVAILABLE"
    bad = client.post("/api/v1/ml/train", json={"tasks": ["lottery"]}, headers=user_headers)
    assert bad.status_code == 422


def test_mid_session_bar_is_ignored_and_stocks_without_forecasts_are_named(
    ml_market: Session, settings: Settings, tracker: Tracker
) -> None:
    calendar = pd.bdate_range("2024-01-01", periods=DAYS)
    last, today = calendar[-1].date(), (calendar[-1] + pd.offsets.BDay(1)).date()
    # A sync at 11:00 IST stored a mid-session "bar" for today for every stock...
    prices, _volumes, market = spiky_market()
    store(
        ml_market, "^NSEI", pd.Series([market.iloc[-1] * 1.05], index=[pd.Timestamp(today)]), None
    )
    for symbol in STOCKS:
        partial = pd.Series([prices[symbol].iloc[-1] * 1.05], index=[pd.Timestamp(today)])
        store(ml_market, symbol, partial, pd.Series([1000.0], index=partial.index))
    # ...and ITC has a hole three days ago (the provider returned no bar that day).
    itc = ml_market.scalar(select(Instrument).where(Instrument.symbol == "ITC.NS"))
    assert itc is not None
    ml_market.execute(
        DailyPrice.__table__.delete().where(
            DailyPrice.instrument_id == itc.id, DailyPrice.trade_date == calendar[-3].date()
        )
    )
    eleven_ist = pd.Timestamp(f"{today} 05:30", tz="UTC").to_pydatetime()
    service = MLService(ml_market, settings, tracker=tracker, now=eleven_ist)
    assert service.cutoff() == last

    (outcome,) = service.train(["volatility"])
    assert outcome.status == "DEPLOYED"
    view = service.predictions("volatility")
    assert view.as_of == last  # not today's unfinished bar
    assert view.last_price_date == last
    assert view.stale is False
    assert {r.symbol for r in view.rows} == set(STOCKS) - {"ITC.NS"}
    assert list(view.missing) == ["ITC.NS"]
    assert str(calendar[-3].date()) in view.missing["ITC.NS"]
    row = ml_market.get(MLModel, outcome.model_id)
    assert row is not None and row.metrics["data"]["last_price_date"] == str(last)

"""Optimisation API end to end: ledger + stored prices -> weights, limits, backtest, storage."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.models import AuditLog, DailyPrice, Instrument, OptimizationResult
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup
from tests.integration.test_analytics_api import weekdays
from tests.portfolio_helpers import Book

D = Decimal
RIL, TCS, HDFC, ITC, NIFTY = "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ITC.NS", "^NSEI"
DAYS = weekdays(date(2023, 1, 2), 420)
# Own (non-market) daily volatility: ITC is the calmest stock, TCS the wildest.
OWN_VOL = {RIL: 0.012, TCS: 0.018, HDFC: 0.010, ITC: 0.005}


def store(session: Session, symbol: str, days: list[date], levels: np.ndarray) -> None:
    instrument = session.scalar(select(Instrument).where(Instrument.symbol == symbol))
    assert instrument is not None
    rows = []
    for day, level in zip(days, levels, strict=True):
        price = D(str(round(float(level), 4)))
        rows.append(
            {
                "instrument_id": instrument.id,
                "trade_date": day,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "adj_close": price,
                "volume": 1000,
                "source": "yfinance",
                "is_synthetic": False,
            }
        )
    session.execute(insert(DailyPrice), rows)


@pytest.fixture
def market(db_session: Session) -> Session:
    seed_reference_data(db_session)
    rng = np.random.default_rng(9)
    factor = rng.normal(0.0006, 0.008, len(DAYS))
    store(db_session, NIFTY, DAYS, 20000 * np.cumprod(1 + factor))
    for symbol, own in OWN_VOL.items():
        moves = 0.0003 + factor + rng.normal(0, own, len(DAYS))
        store(db_session, symbol, DAYS, 1000 * np.cumprod(1 + moves))
    db_session.flush()
    return db_session


@pytest.fixture
def asha(client: TestClient, market: Session) -> dict[str, str]:
    return signup(client, "asha@example.com")


@pytest.fixture
def book(client: TestClient, asha: dict[str, str]) -> Book:
    """RELIANCE and TCS, about half each, plus cash."""
    b = Book(client, asha)
    b.ok(txn_type="DEPOSIT", trade_date=DAYS[0], amount=250_000)
    for symbol in (RIL, TCS):
        b.ok(txn_type="BUY", trade_date=DAYS[0], symbol=symbol, quantity=100, price=1000)
    return b


def run(book: Book, **body: Any) -> Any:
    payload = {"window_days": 252, **body}
    return book.client.post(f"{book.base}/optimization", json=payload, headers=book.headers)


def ok(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def weights(portfolio: dict[str, Any]) -> dict[str, float]:
    return {p["symbol"]: p["weight"] for p in portfolio["positions"]}


def by_method(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["method"]: p for p in report["portfolios"]}


def test_universe_lists_holdings_and_other_companies(book: Book) -> None:
    body = ok(book.get("/optimization/universe"))
    assert {h["symbol"] for h in body["holdings"]} == {RIL, TCS}
    assert sum(h["weight"] for h in body["holdings"]) == pytest.approx(1)
    assert {c["symbol"] for c in body["candidates"]} == {HDFC, ITC}


def test_run_compares_methods_and_prices_the_trades(book: Book, market: Session) -> None:
    report = ok(run(book, symbols=[HDFC, ITC.lower()], max_weight=0.6, cost_rate=0.002))
    portfolios = by_method(report)
    assert list(portfolios) == ["EQUAL_WEIGHT", "MIN_VARIANCE", "RISK_PARITY", "MAX_SHARPE"]
    invested = D(report["invested_value"])
    assert D(report["cash"]) == D("50000.00")
    for p in portfolios.values():
        w = weights(p)
        assert sum(w.values()) == pytest.approx(1)
        assert max(w.values()) <= 0.6 + 1e-5
        assert sum(x["risk_share"] for x in p["positions"]) == pytest.approx(1)
        # Buys and sells cancel out; the cost is charged on both.
        trades = [D(x["trade_amount"]) for x in p["positions"]]
        assert abs(sum(trades)) <= D("0.03")
        traded = sum(abs(t) for t in trades)
        assert abs(D(p["traded_amount"]) - traded) <= D("0.03")
        assert float(p["cost_amount"]) == pytest.approx(float(traded) * 0.002, abs=0.02)
        assert p["turnover"] == pytest.approx(float(traded / invested) / 2, abs=1e-6)
    assert weights(portfolios["EQUAL_WEIGHT"])[HDFC] == pytest.approx(0.25, abs=1e-5)
    assert not portfolios["EQUAL_WEIGHT"]["adjusted"]
    lowest = portfolios["MIN_VARIANCE"]
    assert max(weights(lowest), key=lambda s: weights(lowest)[s]) == ITC  # the calmest stock
    everything = [report["current"], *portfolios.values()]
    assert lowest["volatility"] == min(p["volatility"] for p in everything)
    assert all(
        p["risk_share"] == pytest.approx(0.25, abs=1e-3)
        for p in portfolios["RISK_PARITY"]["positions"]
    )
    frontier = report["frontier"]
    assert frontier[0]["volatility"] == pytest.approx(lowest["volatility"], abs=1e-6)
    assert report["current"]["turnover"] == 0

    test = report["backtest"]
    assert test["available"] and test["rebalances"] == 3  # 419 returns - 252 = 167 days
    assert test["days"] == 167 and test["end"] == DAYS[-1].isoformat()
    assert {s["method"] for s in test["strategies"]} == {*portfolios, "CURRENT", "BENCHMARK"}
    for curve in test["curves"].values():
        assert len(curve) == len(test["curve_dates"])
    assert report["limitations"] and report["assumptions"]


def test_holdings_weights_drop_cash_and_turnover_limit_is_respected(book: Book) -> None:
    report = ok(run(book, symbols=[HDFC, ITC], max_turnover=0.05))
    assert sum(weights(report["current"]).values()) == pytest.approx(1)
    for p in report["portfolios"]:
        assert p["turnover"] <= 0.05 + 1e-5
    assert by_method(report)["EQUAL_WEIGHT"]["adjusted"]


def test_impossible_limits_and_bad_stocks_are_explained(book: Book, market: Session) -> None:
    def error(**body: Any) -> dict[str, Any]:
        response = run(book, **body)
        assert response.status_code == 422, response.text
        return response.json()["error"]  # type: ignore[no-any-return]

    capped = error(max_weight=0.3)
    assert capped["code"] == "INFEASIBLE_LIMITS"
    assert "2 stocks capped at 30% each can hold at most 60%" in capped["message"]
    assert error(symbols=["NOPE.NS"])["code"] == "UNKNOWN_SYMBOL"
    assert error(symbols=[NIFTY])["code"] == "UNKNOWN_SYMBOL"  # an index cannot be bought
    assert error(symbols=["RELIANCE.BO"])["code"] == "DUPLICATE_COMPANY"
    short = error(symbols=["INFY.NS"])  # no prices stored
    assert short["code"] == "INSUFFICIENT_HISTORY" and "INFY.NS (0 days)" in short["message"]
    assert not market.scalars(select(OptimizationResult)).all()  # nothing stored on errors


def test_short_history_gives_weights_but_no_test(book: Book, market: Session) -> None:
    rng = np.random.default_rng(1)
    recent = DAYS[-200:]
    store(market, "INFY.NS", recent, 1500 * np.cumprod(1 + rng.normal(0, 0.01, 200)))
    report = ok(run(book, symbols=["INFY.NS"]))
    assert report["observations"] == 199
    assert any("INFY.NS has prices only from" in w for w in report["warnings"])
    assert not report["backtest"]["available"]
    assert "378 days" in report["backtest"]["reason"]


def test_max_sharpe_says_why_when_nothing_beats_the_risk_free_rate(book: Book) -> None:
    report = ok(run(book, risk_free_rate=0.5))
    sharpe = by_method(report)["MAX_SHARPE"]
    assert sharpe["available"] is False and "risk-free rate" in sharpe["reason"]
    assert sharpe["positions"] == []


def test_runs_are_stored_private_and_audited(
    client: TestClient, book: Book, market: Session
) -> None:
    assert book.get("/optimization/latest").json()["error"]["code"] == "NO_OPTIMIZATION"
    first = ok(run(book))
    second = ok(run(book, symbols=[ITC]))
    assert ok(book.get("/optimization/latest")) == second
    assert ok(book.get(f"/optimization/runs/{first['run_group']}")) == first
    listed = book.get("/optimization/runs").json()
    assert [r["run_group"] for r in listed] == [second["run_group"], first["run_group"]]
    assert listed[0]["stocks"] == 3

    rows = market.scalars(
        select(OptimizationResult).where(OptimizationResult.portfolio_id == book.id)
    ).all()
    mine = [r for r in rows if str(r.run_group) == second["run_group"]]
    assert len(mine) == 4 and sum(r.report is not None for r in mine) == 1
    assert all(sum(r.weights.values()) == pytest.approx(1) for r in mine)
    audits = market.scalars(select(AuditLog).where(AuditLog.action == "optimization.run")).all()
    assert len(audits) == 2

    other = signup(client, "ravi@example.com")
    for path in ("universe", "latest", "runs", f"runs/{first['run_group']}"):
        assert client.get(f"{book.base}/optimization/{path}", headers=other).status_code == 404
    denied = client.post(f"{book.base}/optimization", json={}, headers=other)
    assert denied.status_code == 404
    assert client.get(f"{book.base}/optimization/latest").status_code == 401

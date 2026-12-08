"""Risk API end to end: stored prices -> ledger -> valuation -> VaR, decomposition, stress.

Expected values are recomputed here from the stored prices with plain Python (`statistics`,
`math`), independently of the numpy/pandas engine."""

from __future__ import annotations

import csv
import io
import json
import math
import statistics
from datetime import date
from decimal import Decimal
from statistics import NormalDist
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, RiskAnalysisResult
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup
from tests.integration.test_analytics_api import RIL, TCS, Market, returns_of, weekdays
from tests.portfolio_helpers import Book

D = Decimal
TOL = 1e-9
Z95 = NormalDist().inv_cdf(0.95)
DEPOSIT = D(200_000)


@pytest.fixture
def seeded(db_session: Session) -> Session:
    seed_reference_data(db_session)
    return db_session


@pytest.fixture
def asha(client: TestClient, seeded: Session) -> dict[str, str]:
    return signup(client, "asha@example.com")


def market_of(session: Session, days: int) -> Market:
    return Market(session, weekdays(date(2024, 1, 1), days))


def two_stock_book(client: TestClient, headers: dict[str, str], market: Market) -> Book:
    """100 RELIANCE and 20 TCS bought at the first close, the rest in cash."""
    book = Book(client, headers)
    day = market.days[0]
    book.ok(txn_type="DEPOSIT", trade_date=day, amount=DEPOSIT)
    book.ok(txn_type="BUY", trade_date=day, symbol=RIL, quantity=100, price=market.ril[0])
    book.ok(txn_type="BUY", trade_date=day, symbol=TCS, quantity=20, price=market.tcs[0])
    return book


def post(book: Book, path: str, body: dict[str, Any]) -> Any:
    return book.client.post(f"{book.base}{path}", json=body, headers=book.headers)


def ok(response: Any) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


class Expected:
    """The same quantities, computed by hand from the market's stored prices."""

    def __init__(self, market: Market) -> None:
        self.mv_ril = 100 * market.ril[-1]
        self.mv_tcs = 20 * market.tcs[-1]
        self.cash = DEPOSIT - 100 * market.ril[0] - 20 * market.tcs[0]
        self.total = self.cash + self.mv_ril + self.mv_tcs
        self.w = (float(self.mv_ril / self.total), float(self.mv_tcs / self.total))
        self.r1, self.r2 = returns_of(market.ril), returns_of(market.tcs)
        self.b = returns_of(market.nifty)
        self.portfolio = [
            self.w[0] * a + self.w[1] * b for a, b in zip(self.r1, self.r2, strict=True)
        ]
        var1, var2 = statistics.variance(self.r1), statistics.variance(self.r2)
        cov12 = statistics.covariance(self.r1, self.r2)
        w1, w2 = self.w
        self.sigma = math.sqrt(w1 * w1 * var1 + w2 * w2 * var2 + 2 * w1 * w2 * cov12)
        self.component = (
            w1 * (w1 * var1 + w2 * cov12) / self.sigma,
            w2 * (w2 * var2 + w1 * cov12) / self.sigma,
        )
        self.beta_ril = statistics.covariance(self.r1, self.b) / statistics.variance(self.b)
        self.beta_tcs = statistics.covariance(self.r2, self.b) / statistics.variance(self.b)

    def historical(self, confidence: float) -> tuple[float, float]:
        losses = sorted((-x for x in self.portfolio), reverse=True)
        k = math.ceil(len(losses) * (1 - confidence) - 1e-9)
        return losses[k - 1], sum(losses[:k]) / k


def estimate(report: dict[str, Any], method: str, confidence: float) -> dict[str, Any]:
    result = next(m for m in report["methods"] if m["method"] == method)
    return next(e for e in result["estimates"] if e["confidence"] == confidence)


def test_var_matches_hand_calculation(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 120)
    book = two_stock_book(client, asha, market)
    report = ok(post(book, "/risk/var", {"seed": 7}))
    x = Expected(market)

    assert D(report["total_value"]) == x.total
    assert D(report["cash"]) == x.cash
    assert report["observations"] == 119
    assert report["confidence_levels"] == [0.9, 0.95, 0.99]
    assert report["as_of"] == market.days[-1].isoformat()

    for confidence in (0.9, 0.95, 0.99):
        hist = estimate(report, "historical", confidence)
        var, cvar = x.historical(confidence)
        assert hist["var"] == pytest.approx(var, abs=TOL)
        assert hist["cvar"] == pytest.approx(cvar, abs=TOL)
        assert D(hist["var_amount"]) == (x.total * D(repr(hist["var"]))).quantize(D("0.01"))
        assert "not the maximum possible loss" in hist["statement"]
        for method in ("historical", "parametric", "monte_carlo"):
            e = estimate(report, method, confidence)
            assert e["cvar"] >= e["var"] > 0

    param = estimate(report, "parametric", 0.95)
    assert param["var"] == pytest.approx(Z95 * x.sigma, abs=TOL)
    # 10,000 normal simulations land within a few percent of the closed form.
    mc = estimate(report, "monte_carlo", 0.95)
    assert mc["var"] == pytest.approx(param["var"], rel=0.06)
    assert D(mc["sampling_band_amount"]) > 0

    d = report["decomposition"]
    assert d["daily_sigma"] == pytest.approx(x.sigma, abs=TOL)
    assets = {a["symbol"]: a for a in d["assets"]}
    assert sum(a["risk_share"] for a in d["assets"]) == pytest.approx(1.0, abs=TOL)
    assert assets[RIL]["risk_share"] == pytest.approx(x.component[0] / x.sigma, abs=TOL)
    component_total = sum(D(a["component_var_amount"]) for a in d["assets"])
    assert abs(component_total - D(d["diversified_var_amount"])) <= D("0.02")  # paise rounding
    assert D(d["undiversified_var_amount"]) >= D(d["diversified_var_amount"])
    assert assets[RIL]["beta"] == pytest.approx(x.beta_ril, abs=TOL)
    assert assets[RIL]["beta"] == pytest.approx(1.5, abs=0.01)
    assert d["concentration"]["effective_holdings"] == pytest.approx(
        1 / sum((float(v) / float(x.mv_ril + x.mv_tcs)) ** 2 for v in (x.mv_ril, x.mv_tcs))
    )
    assert d["downside"]["worst_day"] == pytest.approx(min(x.portfolio), abs=TOL)

    hist_method = next(m for m in report["methods"] if m["method"] == "historical")
    assert sum(b["count"] for b in hist_method["distribution"]) == 119
    assert hist_method["assumptions"] and hist_method["limitations"]
    assert any("Thin tail" in line for line in hist_method["limitations"])  # 99% of 119 = 2


def test_multi_day_horizon_scales_and_compounds(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 120)
    book = two_stock_book(client, asha, market)
    one = ok(post(book, "/risk/var", {"seed": 1, "confidence_levels": [0.95]}))
    ten = ok(post(book, "/risk/var", {"seed": 1, "confidence_levels": [0.95], "horizon_days": 10}))
    assert estimate(ten, "parametric", 0.95)["var"] == pytest.approx(
        estimate(one, "parametric", 0.95)["var"] * math.sqrt(10), rel=1e-12
    )
    hist = next(m for m in ten["methods"] if m["method"] == "historical")
    assert hist["observations"] == 110  # 119 daily returns -> 110 overlapping 10-day windows
    assert any("Overlapping windows" in line for line in hist["limitations"])


def test_runs_are_stored_reproducible_and_exportable(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 120)
    book = two_stock_book(client, asha, market)
    first = ok(post(book, "/risk/var", {"seed": 123}))
    second = ok(post(book, "/risk/var", {"seed": 123}))
    assert estimate(first, "monte_carlo", 0.99) == estimate(second, "monte_carlo", 0.99)
    assert first["run_group"] != second["run_group"]

    stored = seeded.scalar(
        select(func.count())
        .select_from(RiskAnalysisResult)
        .where(RiskAnalysisResult.portfolio_id == book.id)
    )
    assert stored == 8  # 3 methods + 1 report row, per run
    audited = seeded.scalars(
        select(AuditLog.details).where(
            AuditLog.action == "risk.var", AuditLog.entity_id == str(book.id)
        )
    ).all()
    assert len(audited) == 2
    assert audited[0]["horizon_days"] == 1 and "run_id" in audited[0]

    latest = ok(book.get("/risk/var/latest"))
    assert latest["run_group"] == second["run_group"]
    assert latest["methods"] == second["methods"]

    runs = ok(book.get("/risk/runs"))
    assert [r["analysis_type"] for r in runs] == ["RISK_DECOMPOSITION"] * 2
    assert runs[0]["headline"].startswith("95.0% 1-day VaR: Hist ₹")
    run = ok(book.get(f"/risk/runs/{runs[0]['id']}"))
    assert run["data_start"] == market.days[1].isoformat()
    assert run["result"]["run_group"] == second["run_group"]

    exported = book.get(f"/risk/runs/{runs[0]['id']}/export", format="csv")
    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert ["VaR and CVaR (losses, positive)"] in rows
    assert sum(1 for r in rows if r and r[0] in ("historical", "parametric", "monte_carlo")) == 9
    as_json = json.loads(book.get(f"/risk/runs/{runs[0]['id']}/export", format="json").content)
    assert as_json["result"]["methods"][0]["method"] == "historical"
    assert as_json["limitations"]


def test_short_history_is_refused_with_the_symbols(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 30)
    book = two_stock_book(client, asha, market)
    response = post(book, "/risk/var", {})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "INSUFFICIENT_HISTORY"
    assert "RELIANCE.NS (29)" in error["message"] and "TCS.NS (29)" in error["message"]
    assert book.get("/risk/var/latest").json()["error"]["code"] == "NO_RISK_RUN"


def test_errors(client: TestClient, asha: dict[str, str], seeded: Session) -> None:
    book = Book(client, asha)
    assert post(book, "/risk/var", {}).json()["error"]["code"] == "NO_TRANSACTIONS"
    response = post(book, "/risk/var", {"confidence_levels": [0.5]})
    assert response.status_code == 422
    response = post(book, "/risk/var", {"horizon_days": 30})
    assert response.status_code == 422
    market = market_of(seeded, 120)
    book.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=1000)
    assert post(book, "/risk/var", {}).json()["error"]["code"] == "NO_POSITIONS"


def test_stress_scenarios_apply_beta_sector_and_symbol_shocks(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 120)
    book = two_stock_book(client, asha, market)
    x = Expected(market)

    library = ok(book.get("/risk/scenarios"))
    keys = [s["key"] for s in library["scenarios"]]
    assert keys[:2] == ["market_down_10", "market_down_20"]
    assert {"largest_holding_down_25", "worst_historical", "volatility_x2"} <= set(keys)
    assert library["symbols"] == [RIL, TCS]
    assert "Information Technology" in library["all_sectors"]

    report = ok(post(book, "/risk/stress", {}))
    results = {r["scenario"]["key"]: r for r in report["results"]}

    down10 = results["market_down_10"]
    lines = {line["symbol"]: line for line in down10["lines"]}
    assert lines[RIL]["shock"] == pytest.approx(-0.1 * x.beta_ril, abs=TOL)
    assert lines[RIL]["rule"] == "market x beta"
    expected = (x.mv_ril * D(repr(-0.1 * x.beta_ril))).quantize(D("0.01")) + (
        x.mv_tcs * D(repr(-0.1 * x.beta_tcs))
    ).quantize(D("0.01"))
    assert abs(D(down10["pnl"]) - expected) <= D("0.02")
    assert D(down10["total_value_after"]) == D(down10["total_value_before"]) + D(down10["pnl"])
    assert D(down10["total_value_before"]) == x.total  # cash included and unchanged

    largest = results["largest_holding_down_25"]
    assert largest["scenario"]["symbol_shocks"] == {RIL: -0.25}
    assert D(largest["pnl"]) == (x.mv_ril * D("-0.25")).quantize(D("0.01"))

    worst = results["worst_historical"]
    assert worst["pnl_pct"] == pytest.approx(min(x.portfolio), abs=1e-6)

    model = {m["key"]: m for m in report["risk_model_stresses"]}
    base = D(model["volatility_x2"]["base_var_amount"])
    assert abs(D(model["volatility_x2"]["stressed_var_amount"]) - 2 * base) <= D("0.02")
    assert D(model["correlation_one"]["stressed_var_amount"]) >= base
    assert report["unavailable"] == []

    custom = ok(
        post(
            book,
            "/risk/stress",
            {
                "custom": [
                    {
                        "name": "Energy and IT shock",
                        "market_shock": -0.05,
                        "sector_shocks": {"Information Technology": -0.2, "Realty": -0.3},
                        "symbol_shocks": {"reliance.ns": -0.1, "HDFCBANK.NS": -0.5},
                    }
                ]
            },
        )
    )
    assert len(custom["results"]) == 1
    result = custom["results"][0]
    lines = {line["symbol"]: line for line in result["lines"]}
    assert (lines[RIL]["shock"], lines[RIL]["rule"]) == (-0.1, "symbol")
    assert (lines[TCS]["shock"], lines[TCS]["rule"]) == (-0.2, "sector")
    assert any("HDFCBANK.NS" in n for n in result["notes"])
    assert any("Realty" in n for n in result["notes"])
    assert custom["risk_model_stresses"] == []

    runs = ok(book.get("/risk/runs"))
    assert [r["analysis_type"] for r in runs] == ["STRESS_TEST", "STRESS_TEST"]
    exported = book.get(f"/risk/runs/{runs[1]['id']}/export").content.decode("utf-8-sig")
    assert "market x beta" in exported


def test_stress_without_history_still_runs_price_scenarios(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 30)
    book = two_stock_book(client, asha, market)
    report = ok(post(book, "/risk/stress", {}))
    keys = [r["scenario"]["key"] for r in report["results"]]
    assert "market_down_10" in keys and "worst_historical" not in keys
    down10 = next(r for r in report["results"] if r["scenario"]["key"] == "market_down_10")
    assert {line["rule"] for line in down10["lines"]} == {"market (beta 1 assumed)"}
    assert any("Beta = 1 assumed" in n for n in down10["notes"])
    assert len(report["unavailable"]) == 3  # historical replay + two risk-model stresses


def test_unknown_scenario_and_other_users(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = market_of(seeded, 120)
    book = two_stock_book(client, asha, market)
    response = post(book, "/risk/stress", {"scenario_keys": ["market_down_99"]})
    assert response.json()["error"]["code"] == "UNKNOWN_SCENARIO"
    only = ok(post(book, "/risk/stress", {"scenario_keys": ["it_down_15"]}))
    assert [r["scenario"]["key"] for r in only["results"]] == ["it_down_15"]
    assert only["risk_model_stresses"] == []

    run_id = ok(book.get("/risk/runs"))[0]["id"]
    ravi = signup(client, "ravi@example.com")
    other = client.get(f"{book.base}/risk/runs/{run_id}", headers=ravi)
    assert other.status_code == 404
    assert client.get(f"{book.base}/risk/runs/{run_id}/export", headers=ravi).status_code == 404

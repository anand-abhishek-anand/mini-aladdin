"""Risk engine: VaR/CVaR models, decomposition, concentration and stress tests.

Expected values are derived by hand in each test (normal quantiles: z90 = 1.28155,
z95 = 1.64485, z99 = 2.32635; phi(z95) = 0.10314)."""

from __future__ import annotations

import math
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from app.engines.risk import var as var_module
from app.engines.risk.decomposition import (
    concentration,
    correlation_stressed_sigma,
    decompose,
    downside,
)
from app.engines.risk.stress import (
    Exposure,
    Scenario,
    apply_scenario,
    builtin_scenarios,
    rate_scenario,
)
from app.engines.risk.var import (
    historical_var,
    horizon_asset_returns,
    monte_carlo_var,
    nearest_psd,
    normal_var,
    parametric_var,
    portfolio_moments,
    tail_statistics,
    z_score,
)

SIGMA = 0.01


def frame(columns: dict[str, list[float]]) -> pd.DataFrame:
    index = pd.bdate_range("2025-01-01", periods=len(next(iter(columns.values()))))
    return pd.DataFrame(columns, index=index)


def two_assets() -> tuple[pd.Series, pd.DataFrame, pd.Series]:
    """A: 1% daily vol, B: 2% daily vol, correlation 0.5, weights 0.6 / 0.3 (10% cash)."""
    cov = pd.DataFrame(
        [[0.0001, 0.5 * 0.01 * 0.02], [0.5 * 0.01 * 0.02, 0.0004]],
        index=["A", "B"],
        columns=["A", "B"],
    )
    return pd.Series([0.0, 0.0], index=["A", "B"]), cov, pd.Series([0.6, 0.3], index=["A", "B"])


# --- quantiles and closed forms -------------------------------------------------------------


@pytest.mark.parametrize(
    ("confidence", "expected"), [(0.90, 1.2815516), (0.95, 1.6448536), (0.99, 2.3263479)]
)
def test_z_scores_match_normal_tables(confidence: float, expected: float) -> None:
    assert z_score(confidence) == pytest.approx(expected, abs=1e-7)


def test_normal_var95_is_1_645_sigma_and_cvar_is_larger() -> None:
    var, cvar = normal_var(0.0, SIGMA, 0.95)
    assert var == pytest.approx(1.6448536 * SIGMA, rel=1e-7)
    # CVaR = sigma * phi(z) / (1 - c) = 0.01 * 0.103136 / 0.05
    assert cvar == pytest.approx(SIGMA * 0.1031356 / 0.05, rel=1e-6)
    assert cvar > var


def test_normal_var_scales_with_square_root_of_time_and_subtracts_drift() -> None:
    var_1, _ = normal_var(0.0, SIGMA, 0.99, 1)
    var_10, _ = normal_var(0.0, SIGMA, 0.99, 10)
    assert var_10 == pytest.approx(var_1 * math.sqrt(10), rel=1e-12)
    with_drift, _ = normal_var(0.001, SIGMA, 0.99, 10)
    assert with_drift == pytest.approx(var_10 - 0.01, rel=1e-12)


def test_confidence_and_horizon_are_validated() -> None:
    with pytest.raises(ValueError, match="confidence"):
        z_score(1.0)
    with pytest.raises(ValueError, match="horizon"):
        normal_var(0.0, SIGMA, 0.95, 0)


# --- empirical tail -------------------------------------------------------------------------


def test_tail_statistics_on_a_known_sample() -> None:
    losses = np.arange(1, 101, dtype=float)  # 1..100
    var, cvar, k = tail_statistics(losses, 0.95)
    # 5 outcomes in the tail: 96..100. VaR is the smallest of them, CVaR their mean.
    assert (var, cvar, k) == (96.0, 98.0, 5)
    var99, cvar99, k99 = tail_statistics(losses, 0.99)
    assert (var99, cvar99, k99) == (100.0, 100.0, 1)


def test_horizon_returns_compound_overlapping_windows() -> None:
    returns = frame({"A": [0.10, -0.10, 0.20]})
    two_day = horizon_asset_returns(returns, 2)["A"].tolist()
    assert two_day == pytest.approx([1.1 * 0.9 - 1, 0.9 * 1.2 - 1])


def test_historical_var_converges_to_normal_on_normal_data() -> None:
    rng = np.random.default_rng(7)
    returns = frame({"A": list(rng.normal(0, SIGMA, 200_000))})
    weights = pd.Series([1.0], index=["A"])
    result = historical_var(returns, weights, 0.95)
    assert result.var == pytest.approx(1.6449 * SIGMA, rel=0.02)
    assert result.cvar == pytest.approx(2.0627 * SIGMA, rel=0.02)
    assert result.observations == 200_000
    assert result.tail_count == 10_000


def test_historical_var_uses_portfolio_weights_and_cash_dilutes_risk() -> None:
    returns = frame({"A": [-0.10, 0.02, 0.01, 0.03], "B": [0.04, -0.20, 0.0, 0.01]})
    # 50% A, 25% B, 25% cash: day returns -0.04, -0.04, 0.005, 0.0175.
    result = historical_var(returns, pd.Series([0.5, 0.25], index=["A", "B"]), 0.75)
    assert result.var == pytest.approx(0.04)
    assert result.cvar == pytest.approx(0.04)
    assert result.details["worst_loss_in_sample"] == pytest.approx(0.04)


@pytest.mark.parametrize("confidence", [0.90, 0.95, 0.99])
def test_cvar_is_never_below_var(confidence: float) -> None:
    rng = np.random.default_rng(1)
    returns = frame(
        {"A": list(rng.standard_t(3, 2_000) * 0.01), "B": list(rng.normal(0, 0.02, 2_000))}
    )
    weights = pd.Series([0.7, 0.3], index=["A", "B"])
    for horizon in (1, 5):
        result = historical_var(returns, weights, confidence, horizon)
        assert result.cvar >= result.var


def test_missing_asset_or_gap_is_refused() -> None:
    returns = frame({"A": [0.01, float("nan"), 0.02]})
    with pytest.raises(ValueError, match="gaps"):
        historical_var(returns, pd.Series([1.0], index=["A"]), 0.95)
    with pytest.raises(ValueError, match="no returns for: B"):
        historical_var(returns, pd.Series([1.0], index=["B"]), 0.95)


# --- parametric and Monte Carlo -------------------------------------------------------------


def test_parametric_var_uses_the_full_covariance() -> None:
    mean, cov, weights = two_assets()
    # w'Sw = 0.36e-4 + 0.09 * 4e-4 + 2 * 0.6 * 0.3 * 1e-4 = 1.08e-4
    _, sigma = portfolio_moments(mean, cov, weights)
    assert sigma == pytest.approx(math.sqrt(1.08e-4), rel=1e-12)
    result = parametric_var(mean, cov, weights, 0.99, 5)
    assert result.var == pytest.approx(2.3263479 * math.sqrt(1.08e-4) * math.sqrt(5), rel=1e-7)


def test_parametric_var_ignores_mean_unless_asked() -> None:
    mean, cov, weights = two_assets()
    mean = pd.Series([0.001, 0.002], index=["A", "B"])
    plain = parametric_var(mean, cov, weights, 0.95)
    drifted = parametric_var(mean, cov, weights, 0.95, include_mean=True)
    assert drifted.var == pytest.approx(plain.var - (0.6 * 0.001 + 0.3 * 0.002))


def test_monte_carlo_normal_matches_parametric_and_is_reproducible() -> None:
    mean, cov, weights = two_assets()
    expected = parametric_var(mean, cov, weights, 0.95)
    first = monte_carlo_var(mean, cov, weights, 0.95, simulations=200_000, seed=11)
    again = monte_carlo_var(mean, cov, weights, 0.95, simulations=200_000, seed=11)
    assert first.var == again.var
    assert first.var == pytest.approx(expected.var, rel=0.02)
    assert first.cvar == pytest.approx(expected.cvar, rel=0.02)
    assert first.details["sampling_band"] < 0.02 * first.var


def test_student_t_has_a_fatter_99_tail_with_the_same_volatility() -> None:
    mean, cov, weights = two_assets()
    normal = monte_carlo_var(mean, cov, weights, 0.99, simulations=200_000, seed=3)
    fat = monte_carlo_var(
        mean, cov, weights, 0.99, simulations=200_000, seed=3, distribution="student_t"
    )
    # t(5) scaled to unit variance: 99% quantile 3.3649 * sqrt(3/5) = 2.606 vs 2.326 (normal).
    assert fat.var / normal.var == pytest.approx(2.606 / 2.326, rel=0.03)


def test_monte_carlo_compounds_multi_day_losses() -> None:
    mean, cov, weights = two_assets()
    ten_day = monte_carlo_var(mean, cov, weights, 0.99, 10, simulations=50_000, seed=5)
    one_day = monte_carlo_var(mean, cov, weights, 0.99, 1, simulations=50_000, seed=5)
    assert ten_day.var == pytest.approx(one_day.var * math.sqrt(10), rel=0.05)


def test_chunked_simulation_matches_one_block(monkeypatch: pytest.MonkeyPatch) -> None:
    mean, cov, _ = two_assets()
    args = (mean.to_numpy(), cov.to_numpy(), 5, 1_000, 9)
    whole = var_module.simulate_asset_returns(*args)
    monkeypatch.setattr(var_module, "CHUNK_DRAWS", 70)  # 7 paths per chunk
    chunked = var_module.simulate_asset_returns(*args)
    assert chunked.shape == (1_000, 2)
    np.testing.assert_array_equal(chunked, whole)


def test_non_psd_covariance_is_repaired() -> None:
    broken = np.array([[1.0, 0.9, 0.9], [0.9, 1.0, -0.9], [0.9, -0.9, 1.0]])
    assert np.linalg.eigvalsh(broken).min() < 0
    repaired, changed = nearest_psd(broken)
    assert changed
    assert np.linalg.eigvalsh(repaired).min() > -1e-12


# --- decomposition --------------------------------------------------------------------------


def test_component_contributions_sum_to_the_total() -> None:
    _, cov, weights = two_assets()
    result = decompose(cov, weights, 0.95, 10)
    assert sum(a.component for a in result.assets) == pytest.approx(result.sigma, rel=1e-12)
    assert sum(a.risk_share for a in result.assets) == pytest.approx(1.0, rel=1e-12)
    assert sum(a.component_var for a in result.assets) == pytest.approx(
        result.diversified_var, rel=1e-12
    )
    # B is 1/3 of the invested weight but carries most of the risk:
    # (Sw)_B = 0.6 * 1e-4 + 0.3 * 4e-4 = 1.8e-4; component = 0.3 * 1.8e-4 / sigma.
    b = result.assets[1]
    assert b.risk_share == pytest.approx(0.3 * 1.8e-4 / 1.08e-4, rel=1e-12)
    assert b.beta_to_portfolio == pytest.approx(1.8e-4 / 1.08e-4, rel=1e-12)


def test_diversification_ratio_root_two_for_two_uncorrelated_equal_assets() -> None:
    cov = pd.DataFrame(np.eye(2) * 1e-4, index=["A", "B"], columns=["A", "B"])
    result = decompose(cov, pd.Series([0.5, 0.5], index=["A", "B"]), 0.95)
    assert result.diversification_ratio == pytest.approx(math.sqrt(2))
    assert result.average_correlation == pytest.approx(0.0)
    perfectly = pd.DataFrame(np.full((2, 2), 1e-4), index=["A", "B"], columns=["A", "B"])
    weights = pd.Series([0.5, 0.5], index=["A", "B"])
    assert decompose(perfectly, weights, 0.95).diversification_ratio == pytest.approx(1.0)
    assert correlation_stressed_sigma(cov, weights) == pytest.approx(0.01)


def test_concentration_is_measured_on_the_invested_part() -> None:
    result = concentration(
        {"TCS": 0.3, "INFY": 0.3, "ITC": 0.2},
        {"TCS": "Information Technology", "INFY": "Information Technology", "ITC": None},
    )
    shares = [0.375, 0.375, 0.25]
    assert result.hhi == pytest.approx(sum(s * s for s in shares))
    assert result.effective_holdings == pytest.approx(1 / result.hhi)
    assert result.top_holding_weight == pytest.approx(0.375)
    assert result.sector_weights == pytest.approx(
        {"Information Technology": 0.75, "Unclassified": 0.25}
    )
    assert any("TCS is 37.5%" in f for f in result.flags)
    assert any("Information Technology is 75.0%" in f for f in result.flags)
    assert any("Effective number of holdings is 2.9" in f for f in result.flags)


def test_downside_statistics() -> None:
    r = pd.Series([0.01, -0.02, -0.01, 0.03], index=pd.bdate_range("2025-01-01", periods=4))
    result = downside(r, 2)
    assert result.semi_deviation == pytest.approx(math.sqrt((0.0004 + 0.0001) / 4))
    assert result.worst_day == -0.02
    assert result.worst_day_date == "2025-01-02"
    assert result.worst_window == pytest.approx(0.98 * 0.99 - 1)
    assert result.share_of_down_days == 0.5


# --- stress ---------------------------------------------------------------------------------


def book() -> list[Exposure]:
    return [
        Exposure("1", "TCS", "Information Technology", Decimal("100000"), 0.8),
        Exposure("2", "HDFCBANK", "Financial Services", Decimal("50000"), 1.2),
        Exposure("3", "NEWCO", "Healthcare", Decimal("20000"), None),
    ]


def test_market_shock_is_beta_scaled_and_cash_is_untouched() -> None:
    result = apply_scenario(book(), builtin_scenarios(None)[0], cash=Decimal("30000"))
    by_symbol = {line.symbol: line for line in result.lines}
    assert by_symbol["TCS"].pnl == Decimal("-8000.00")  # 100000 * 0.8 * -10%
    assert by_symbol["HDFCBANK"].pnl == Decimal("-6000.00")  # 50000 * 1.2 * -10%
    assert by_symbol["NEWCO"].pnl == Decimal("-2000.00")  # beta 1 assumed
    assert by_symbol["NEWCO"].rule == "market (beta 1 assumed)"
    assert result.beta_assumed == ["NEWCO"]
    assert result.pnl == Decimal("-16000.00")
    assert result.total_value_before == Decimal("200000")
    assert result.total_value_after == Decimal("184000.00")
    assert result.pnl_pct == pytest.approx(-0.08)
    assert result.lines[0].symbol == "TCS"  # worst first


def test_symbol_beats_sector_beats_market() -> None:
    scenario = Scenario(
        key="custom",
        name="Custom",
        description="",
        market_shock=-0.05,
        sector_shocks={"Information Technology": -0.15, "Financial Services": -0.10},
        symbol_shocks={"HDFCBANK": 0.02},
    )
    lines = {line.symbol: line for line in apply_scenario(book(), scenario, Decimal(0)).lines}
    assert (lines["TCS"].shock, lines["TCS"].rule) == (-0.15, "sector")
    assert (lines["HDFCBANK"].shock, lines["HDFCBANK"].rule) == (0.02, "symbol")
    assert lines["NEWCO"].rule == "market (beta 1 assumed)"


def test_sector_shock_leaves_other_holdings_unchanged() -> None:
    it_shock = next(s for s in builtin_scenarios(None) if s.key == "it_down_15")
    result = apply_scenario(book(), it_shock, Decimal(0))
    assert result.pnl == Decimal("-15000.00")
    assert {line.symbol for line in result.lines if line.pnl == 0} == {"HDFCBANK", "NEWCO"}


def test_largest_holding_scenario_and_rate_scenarios() -> None:
    library = builtin_scenarios("TCS")
    single = next(s for s in library if s.key == "largest_holding_down_25")
    assert apply_scenario(book(), single, Decimal(0)).pnl == Decimal("-25000.00")
    up = apply_scenario(book(), rate_scenario(100), Decimal(0))
    down = apply_scenario(book(), rate_scenario(-100), Decimal(0))
    # +100 bp: IT +1%, financials -3%, healthcare 0%.
    assert up.pnl == Decimal("1000.00") + Decimal("-1500.00")
    assert down.pnl == -up.pnl
    assert rate_scenario(100).illustrative


def test_shocks_outside_the_allowed_range_are_rejected() -> None:
    with pytest.raises(ValueError, match="outside"):
        Scenario(key="x", name="x", description="", market_shock=-1.5)


def test_beta_cannot_push_a_loss_past_100_percent() -> None:
    risky = [Exposure("1", "X", None, Decimal("1000"), 3.0)]
    crash = Scenario(key="x", name="x", description="", market_shock=-0.5)
    assert apply_scenario(risky, crash, Decimal(0)).pnl == Decimal("-1000.00")

"""Risk for one portfolio: VaR/CVaR (three models), risk decomposition and stress tests.

Pipeline:

    ledger + closes ─► valuation (M4) ─► holdings and weights on the last fully valued day
    adjusted closes over the lookback ─► daily asset returns (complete rows only)
                                             │
              historical / parametric / Monte Carlo VaR, decomposition, stress tests

Rules this service keeps:

* **Refuse, don't drop.** A holding without enough return history makes VaR fail with the
  list of such holdings. Silently leaving it out would understate the risk.
* **Every run is stored** in `risk_analysis_results` with its parameters, data window,
  assumptions and limitations, so any number can be traced and reproduced (Monte Carlo seeds
  included).
* **VaR is never called the maximum loss.** Each estimate comes with a sentence saying so.
"""

from __future__ import annotations

import csv
import io
import json
import math
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DomainValidationError, InsufficientDataError, NotFoundError
from app.core.logging import request_id_ctx
from app.engines.analytics import performance as perf
from app.engines.analytics.performance import InsufficientHistoryError
from app.engines.market_data.calendar import IST
from app.engines.portfolio.valuation import events_after
from app.engines.risk import decomposition as decomp
from app.engines.risk import stress as stress_engine
from app.engines.risk import var as var_engine
from app.models import AuditLog, Instrument, Portfolio, RiskAnalysisResult, User
from app.models.enums import RiskAnalysisType, RunStatus
from app.providers.registry import ProviderRegistry
from app.repositories import analytics_repository as analytics_repo
from app.repositories import portfolio_repository as repo
from app.repositories import risk_repository as risk_repo
from app.schemas.risk import (
    AssetRiskOut,
    ConcentrationOut,
    CustomScenario,
    DecompositionOut,
    DownsideOut,
    HistogramBin,
    MethodResult,
    ModelStressOut,
    RiskReport,
    RiskRunOut,
    RiskRunSummary,
    ScenarioLibrary,
    ScenarioOut,
    StressLineOut,
    StressReport,
    StressRequest,
    StressResultOut,
    VaREstimate,
    VaRRequest,
)
from app.services.analytics_service import compute_valuation

PAISE = Decimal("0.01")
METHOD_TYPES = {
    "historical": RiskAnalysisType.HISTORICAL_VAR,
    "parametric": RiskAnalysisType.PARAMETRIC_VAR,
    "monte_carlo": RiskAnalysisType.MONTE_CARLO_VAR,
}
REPORT_TYPES = (RiskAnalysisType.RISK_DECOMPOSITION, RiskAnalysisType.STRESS_TEST)
SMALL_TAIL = 10  # fewer tail outcomes than this and the estimate is flagged as noisy
HISTORICAL_KEY = "worst_historical"
MODEL_STRESS_KEYS = ("volatility_x2", "correlation_one")

VAR_NOTES = [
    "VaR is a threshold, not the maximum loss: on the worst (1 - confidence) share of outcomes "
    "the loss is larger, sometimes much larger. CVaR (Expected Shortfall) is the average loss "
    "in that tail.",
    "VaR and CVaR are shown as positive losses, in rupees and as a share of the total value "
    "including cash. Cash is treated as riskless.",
    "All three models use today's holdings and weights, held unchanged over the horizon, and "
    "the same window of daily total-return prices (adjusted closes).",
    "The three models disagree by design: their spread is a measure of model risk.",
]
STRESS_ASSUMPTIONS = [
    "Each scenario is an instant move applied to today's holdings; cash is unchanged.",
    "Equity P&L is linear: a holding's value moves one-for-one with its price.",
    "A holding's shock comes from the most specific rule: symbol, then sector, then the market "
    "shock times its beta to the benchmark.",
]
STRESS_LIMITATIONS = [
    "A stress test has no probability attached: it shows how bad, not how likely.",
    "Moves are instantaneous: no trading, rebalancing or recovery during the scenario.",
    "Second-order effects (liquidity, gaps, contagion between sectors) are not modelled.",
]


def _rupees(amount: Decimal) -> Decimal:
    return amount.quantize(PAISE, rounding=ROUND_HALF_EVEN)


def _times(value: Decimal, fraction: float) -> Decimal:
    return _rupees(value * Decimal(repr(fraction)))


def inr(amount: Decimal) -> str:
    """Indian digit grouping for sentences: 1234567 -> ₹12,34,567."""
    whole = f"{abs(amount):.0f}"
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ("-" if amount < 0 else "") + "₹" + ",".join([*groups, tail])


def _pct(value: float, digits: int = 0) -> str:
    return f"{value * 100:.{digits}f}%"


def _days(h: int) -> str:
    return "1 trading day" if h == 1 else f"{h} trading days"


@dataclass
class Position:
    instrument: Instrument
    market_value: Decimal

    @property
    def key(self) -> str:
        return str(self.instrument.id)


@dataclass
class Book:
    """Holdings on the last fully valued day."""

    portfolio: Portfolio
    source: str
    synthetic: bool
    as_of: date
    total_value: Decimal
    cash: Decimal
    positions: list[Position]
    benchmark_id: int | None
    warnings: list[str]

    @property
    def invested(self) -> Decimal:
        return sum((p.market_value for p in self.positions), Decimal(0))

    def weights(self) -> pd.Series:
        return pd.Series(
            {p.key: float(p.market_value / self.total_value) for p in self.positions},
            dtype=float,
        )


@dataclass
class History:
    returns: pd.DataFrame  # complete rows, columns = position keys
    mean: pd.Series
    covariance: pd.DataFrame
    betas: dict[str, float | None]
    counts: dict[str, int]
    lookback_days: int

    @property
    def start(self) -> date:
        first: date = pd.Timestamp(self.returns.index[0]).date()
        return first

    @property
    def end(self) -> date:
        last: date = pd.Timestamp(self.returns.index[-1]).date()
        return last

    @property
    def window(self) -> str:
        return f"{self.start} to {self.end}"


class RiskService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        registry: ProviderRegistry,
        user: User,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session = session
        self.settings = settings
        self.registry = registry
        self.user = user
        self.now = now

    # --- inputs ---------------------------------------------------------------------------------

    def _portfolio(self, portfolio_id: uuid.UUID) -> Portfolio:
        portfolio = repo.get_owned_portfolio(self.session, portfolio_id, self.user.id)
        if portfolio is None:
            raise NotFoundError("Portfolio not found", code="PORTFOLIO_NOT_FOUND")
        return portfolio

    def _book(self, portfolio_id: uuid.UUID, price_source: str | None) -> Book:
        portfolio = self._portfolio(portfolio_id)
        provider = self.registry.get(price_source)
        today = self.now().astimezone(IST).date()
        run = compute_valuation(self.session, portfolio, provider.name, self.settings, today)
        complete = [d for d in run.days if d.is_complete]
        if not complete:
            raise InsufficientDataError(
                "No day on which every holding has a price: sync prices under Market data.",
                code="NO_DATA_IN_WINDOW",
            )
        day = complete[-1]
        assert day.total_value is not None
        positions = [
            Position(run.instruments[iid], mark.market_value)
            for iid, mark in day.positions.items()
            if mark.quantity > 0 and mark.market_value is not None and mark.market_value > 0
        ]
        if not positions:
            raise InsufficientDataError(
                "The portfolio holds no securities: risk needs at least one open position.",
                code="NO_POSITIONS",
            )
        if day.total_value <= 0:
            raise InsufficientDataError("Total value is not positive", code="NO_POSITIONS")
        warnings: list[str] = []
        if provider.info.is_synthetic:
            warnings.append(
                "Computed from SYNTHETIC demo prices: the numbers illustrate the method only."
            )
        if day is not run.days[-1]:
            warnings.append(
                f"Holdings are valued as of {day.day}, the last day with a price for every "
                f"holding (later days have gaps)."
            )
        later = events_after(run.events, run.days[-1].day)
        if later:
            warnings.append(
                f"{later} transaction(s) dated after the last stored price are not included."
            )
        return Book(
            portfolio=portfolio,
            source=provider.name,
            synthetic=provider.info.is_synthetic,
            as_of=day.day,
            total_value=day.total_value,
            cash=day.cash,
            positions=sorted(positions, key=lambda p: p.market_value, reverse=True),
            benchmark_id=run.benchmark_instrument_id,
            warnings=warnings,
        )

    def _history(self, book: Book, lookback_days: int | None) -> History:
        lookback = lookback_days or self.settings.risk_lookback_days
        min_obs = self.settings.risk_min_observations
        ids = [p.instrument.id for p in book.positions]
        columns = ids + ([book.benchmark_id] if book.benchmark_id else [])
        prices = analytics_repo.return_prices(
            self.session,
            columns,
            book.source,
            book.as_of - timedelta(days=lookback),
            book.as_of,
        ).reindex(columns=columns)
        returns = (prices / prices.shift(1) - 1).iloc[1:]
        counts = {iid: int(returns[iid].notna().sum()) for iid in ids}
        short = {
            p.instrument.symbol: counts[p.instrument.id]
            for p in book.positions
            if counts[p.instrument.id] < min_obs
        }
        if short:
            listed = ", ".join(f"{s} ({n})" for s, n in short.items())
            raise InsufficientDataError(
                f"Risk needs at least {min_obs} daily returns for every holding in the last "
                f"{lookback} days. Too short: {listed}. Sync their history under Market data "
                "(holdings are never silently left out: that would understate the risk).",
                code="INSUFFICIENT_HISTORY",
                details={"short": short, "required": min_obs},
            )
        complete = returns[ids].dropna()
        if len(complete) < min_obs:
            raise InsufficientDataError(
                f"Only {len(complete)} days on which every holding has a return (need "
                f"{min_obs}). The holdings' price histories overlap too little.",
                code="INSUFFICIENT_HISTORY",
                details={"complete_rows": len(complete), "required": min_obs},
            )
        complete.columns = [str(c) for c in complete.columns]
        betas: dict[str, float | None] = {}
        bench = (
            returns[book.benchmark_id].dropna()
            if book.benchmark_id is not None
            else pd.Series(dtype=float)
        )
        for key in complete.columns:
            try:
                betas[key] = perf.beta(complete[key], bench, min_obs=min_obs)
            except InsufficientHistoryError:
                betas[key] = None
        return History(
            returns=complete,
            mean=complete.mean(),
            covariance=complete.cov(ddof=1),
            betas=betas,
            counts={str(k): v for k, v in counts.items()},
            lookback_days=lookback,
        )

    # --- VaR ------------------------------------------------------------------------------------

    def value_at_risk(self, portfolio_id: uuid.UUID, request: VaRRequest) -> RiskReport:
        book = self._book(portfolio_id, request.price_source)
        history = self._history(book, request.lookback_days)
        weights = book.weights()
        h = request.horizon_days
        levels = request.confidence_levels
        seed = request.seed if request.seed is not None else secrets.randbelow(2**31)
        simulations = request.simulations or self.settings.risk_simulations
        created = self.now()
        group = uuid.uuid4()
        warnings = list(book.warnings)

        _, repaired = var_engine.nearest_psd(history.covariance.to_numpy())
        if repaired:
            warnings.append(
                "The sample covariance had small negative eigenvalues (rounding); they were "
                "clipped to zero for the Monte Carlo simulation."
            )

        hist_outcomes = var_engine.historical_outcomes(history.returns, weights, h)
        mc_outcomes = var_engine.monte_carlo_outcomes(
            history.mean,
            history.covariance,
            weights,
            h,
            simulations=simulations,
            seed=seed,
            distribution=request.distribution,
            degrees_of_freedom=request.degrees_of_freedom,
            include_mean=request.include_mean,
        )
        methods = [
            self._historical(book, history, hist_outcomes, levels, h),
            self._parametric(book, history, weights, levels, h, request.include_mean),
            self._monte_carlo(book, history, mc_outcomes, levels, h, request, seed, simulations),
        ]
        decomposition = self._decomposition(book, history, weights, levels, h)
        report = RiskReport(
            portfolio_id=book.portfolio.id,
            run_group=group,
            created_at=created,
            price_source=book.source,
            prices_synthetic=book.synthetic,
            as_of=book.as_of,
            total_value=_rupees(book.total_value),
            cash=_rupees(book.cash),
            invested_value=_rupees(book.invested),
            data_start=history.start,
            data_end=history.end,
            observations=len(history.returns),
            horizon_days=h,
            lookback_days=history.lookback_days,
            confidence_levels=levels,
            methods=methods,
            decomposition=decomposition,
            warnings=warnings + self._beta_warning(book, history),
            notes=VAR_NOTES,
        )
        parameters = {
            "run_group": str(group),
            "confidence_levels": levels,
            "horizon_days": h,
            "lookback_days": history.lookback_days,
            "price_source": book.source,
            "as_of": book.as_of.isoformat(),
            "total_value": str(report.total_value),
        }
        rows = [
            self._row(
                book.portfolio.id,
                METHOD_TYPES[m.method],
                m.model,
                levels[0] if len(levels) == 1 else None,
                h,
                history,
                {**parameters, **m.parameters, "headline": self._method_headline(m)},
                m.model_dump(mode="json"),
                m.assumptions,
                m.limitations,
                created,
                m.run_id,
            )
            for m in methods
        ]
        rows.append(
            self._row(
                book.portfolio.id,
                RiskAnalysisType.RISK_DECOMPOSITION,
                "VaR report: historical, parametric and Monte Carlo + risk decomposition",
                decomposition.confidence,
                h,
                history,
                {**parameters, "headline": self._report_headline(report)},
                report.model_dump(mode="json"),
                decomposition.assumptions,
                decomposition.limitations,
                created,
                decomposition.run_id,
            )
        )
        risk_repo.add_runs(self.session, rows)
        self._audit("risk.var", book.portfolio.id, decomposition.run_id, parameters)
        self.session.commit()
        return report

    def _estimate(self, book: Book, result: var_engine.VaRResult, model_phrase: str) -> VaREstimate:
        c, h = result.confidence, result.horizon_days
        var_amount = _times(book.total_value, result.var)
        cvar_amount = _times(book.total_value, result.cvar)
        band = result.details.get("sampling_band")
        if var_amount > 0:
            statement = (
                f"{model_phrase}: with {_pct(c, 1 if c * 100 % 1 else 0)} confidence, the loss "
                f"over {_days(h)} should not exceed {inr(var_amount)} "
                f"({_pct(result.var, 2)}). On the worst {_pct(1 - c, 1 if c * 1000 % 10 else 0)} "
                f"of outcomes it is larger, averaging {inr(cvar_amount)} (CVaR). "
                "VaR is not the maximum possible loss."
            )
        else:
            statement = (
                f"{model_phrase}: at {_pct(c)} confidence the model expects no loss over "
                f"{_days(h)} (the sample's gains outweigh its losses at this level). This is a "
                "property of the data window, not a guarantee."
            )
        return VaREstimate(
            confidence=c,
            var=result.var,
            var_amount=var_amount,
            cvar=result.cvar,
            cvar_amount=cvar_amount,
            tail_count=result.tail_count,
            sampling_band_amount=_times(book.total_value, band) if band is not None else None,
            statement=statement,
        )

    def _historical(
        self,
        book: Book,
        history: History,
        outcomes: np.ndarray,
        levels: list[float],
        h: int,
    ) -> MethodResult:
        results = [var_engine.empirical_var("historical", outcomes, c, h) for c in levels]
        n = len(outcomes)
        windows = f"{n} daily returns" if h == 1 else f"{n} overlapping {h}-day windows"
        limitations = [
            f"Only as good as the window: a crash that is not in {history.window} is not in "
            "the estimate, and a calm year gives a low VaR.",
            "Every past outcome gets the same weight, whether it was last week or last year.",
        ]
        if h > 1:
            limitations.append(
                f"Overlapping windows reuse each day up to {h} times, so the {n} outcomes hold "
                f"far fewer independent observations ({n // h} non-overlapping)."
            )
        thin = [r for r in results if r.tail_count < SMALL_TAIL]
        if thin:
            limitations.append(
                "Thin tail: "
                + ", ".join(f"{_pct(r.confidence, 1)} rests on {r.tail_count}" for r in thin)
                + " outcome(s), so those estimates are noisy. A longer lookback helps."
            )
        return MethodResult(
            run_id=uuid.uuid4(),
            method="historical",
            model=f"Historical simulation ({windows}, {history.window})",
            observations=n,
            estimates=[self._estimate(book, r, "Historical") for r in results],
            worst_loss_in_sample=float(-outcomes.min()),
            distribution=self._bins(outcomes),
            parameters={"windows": n},
            assumptions=[
                f"Today's weights are run through the actual daily asset returns of "
                f"{history.window}.",
                f"Each past {_days(h)} window is an equally likely scenario for the next "
                f"{_days(h)}.",
                "No distribution is assumed: fat tails and skew in the window are kept.",
            ],
            limitations=limitations,
        )

    def _parametric(
        self,
        book: Book,
        history: History,
        weights: pd.Series,
        levels: list[float],
        h: int,
        include_mean: bool,
    ) -> MethodResult:
        results = [
            var_engine.parametric_var(
                history.mean, history.covariance, weights, c, h, include_mean=include_mean
            )
            for c in levels
        ]
        sigma = results[0].details["daily_sigma"]
        periods = self.settings.trading_days_per_year
        return MethodResult(
            run_id=uuid.uuid4(),
            method="parametric",
            model="Parametric (variance-covariance), normal distribution"
            + (", sample mean included" if include_mean else ", zero mean"),
            observations=len(history.returns),
            estimates=[self._estimate(book, r, "Parametric") for r in results],
            parameters={
                "daily_sigma": sigma,
                "annual_volatility": sigma * math.sqrt(periods),
                "include_mean": include_mean,
            },
            assumptions=[
                f"Portfolio returns are normal with the covariance of {history.window} "
                f"(daily sigma {_pct(sigma, 3)}).",
                "VaR = z x sigma x sqrt(h): days are independent, so volatility grows with the "
                "square root of the horizon.",
                "Mean return included."
                if include_mean
                else "Mean return taken as zero (a "
                "year's sample mean is mostly noise, and a lucky year would lower VaR).",
            ],
            limitations=[
                "Real returns have fatter tails than the normal: at 99% this model usually "
                "understates the loss. Compare it with the historical result.",
                "Volatility and correlations are assumed constant; both rise in a crisis.",
            ],
        )

    def _monte_carlo(
        self,
        book: Book,
        history: History,
        outcomes: np.ndarray,
        levels: list[float],
        h: int,
        request: VaRRequest,
        seed: int,
        simulations: int,
    ) -> MethodResult:
        results = [var_engine.empirical_var("monte_carlo", outcomes, c, h) for c in levels]
        dist = (
            f"Student-t ({request.degrees_of_freedom} degrees of freedom)"
            if request.distribution == "student_t"
            else "normal"
        )
        estimates = [self._estimate(book, r, "Monte Carlo") for r in results]
        bands = ", ".join(
            f"{_pct(e.confidence, 1)} +/-{inr(e.sampling_band_amount or Decimal(0))}"
            for e in estimates
        )
        return MethodResult(
            run_id=uuid.uuid4(),
            method="monte_carlo",
            model=f"Monte Carlo ({simulations:,} simulations, multivariate {dist}, seed {seed})",
            observations=simulations,
            estimates=estimates,
            worst_loss_in_sample=float(-outcomes.min()),
            distribution=self._bins(outcomes),
            parameters={
                "simulations": simulations,
                "seed": seed,
                "distribution": request.distribution,
                "degrees_of_freedom": request.degrees_of_freedom,
                "include_mean": request.include_mean,
            },
            assumptions=[
                f"Daily asset returns are drawn independently from a multivariate {dist} with "
                f"the sample covariance of {history.window}, then compounded over "
                f"{_days(h)}.",
                f"Seed {seed}: running again with the same seed and data reproduces the result "
                "exactly.",
                "Mean return included."
                if request.include_mean
                else "Mean return taken as zero, as in the parametric model.",
            ],
            limitations=[
                f"Sampling error (approximate 95% band from {simulations:,} simulations): {bands}.",
                "It inherits its distribution assumption: with the normal it converges to the "
                "parametric result; Student-t fattens the tails but keeps the covariance.",
                "No volatility clustering: calm and turbulent days are drawn alike.",
            ],
        )

    @staticmethod
    def _bins(outcomes: np.ndarray) -> list[HistogramBin]:
        return [HistogramBin(start=a, end=b, count=n) for a, b, n in var_engine.histogram(outcomes)]

    def _decomposition(
        self,
        book: Book,
        history: History,
        weights: pd.Series,
        levels: list[float],
        h: int,
    ) -> DecompositionOut:
        confidence = 0.95 if 0.95 in levels else levels[-1]
        periods = self.settings.trading_days_per_year
        root_p = math.sqrt(periods)
        result = decomp.decompose(history.covariance, weights, confidence, h)
        by_key = {a.key: a for a in result.assets}
        assets = [
            AssetRiskOut(
                instrument_id=p.instrument.id,
                symbol=p.instrument.symbol,
                name=p.instrument.name,
                sector=p.instrument.sector,
                market_value=_rupees(p.market_value),
                weight=by_key[p.key].weight,
                volatility=by_key[p.key].volatility * root_p,
                beta=history.betas.get(p.key),
                marginal_contribution=by_key[p.key].marginal,
                risk_share=by_key[p.key].risk_share,
                component_var_amount=_times(book.total_value, by_key[p.key].component_var),
                standalone_var_amount=_times(book.total_value, by_key[p.key].standalone_var),
                observations=history.counts[p.key],
            )
            for p in book.positions
        ]
        conc = decomp.concentration(
            {p.instrument.symbol: float(p.market_value) for p in book.positions},
            {p.instrument.symbol: p.instrument.sector for p in book.positions},
        )
        portfolio_returns = var_engine.portfolio_returns(history.returns, weights)
        down = decomp.downside(portfolio_returns, h)
        return DecompositionOut(
            run_id=uuid.uuid4(),
            confidence=confidence,
            volatility=result.sigma * root_p,
            daily_sigma=result.sigma,
            diversification_ratio=result.diversification_ratio,
            diversified_var_amount=_times(book.total_value, result.diversified_var),
            undiversified_var_amount=_times(book.total_value, result.undiversified_var),
            average_correlation=result.average_correlation,
            assets=assets,
            concentration=ConcentrationOut(
                hhi=conc.hhi,
                effective_holdings=conc.effective_holdings,
                top_holding_weight=conc.top_holding_weight,
                top_five_weight=conc.top_five_weight,
                sector_weights=conc.sector_weights,
                sector_hhi=conc.sector_hhi,
                flags=conc.flags,
            ),
            downside=DownsideOut(
                semi_deviation=down.semi_deviation * root_p,
                worst_day=down.worst_day,
                worst_day_date=down.worst_day_date,
                worst_window=down.worst_window,
                worst_window_end=down.worst_window_end,
                share_of_down_days=down.share_of_down_days,
            ),
            assumptions=[
                "Volatility is split with Euler's rule: component_i = w_i x (Sigma w)_i / "
                "sigma_p. Components add up exactly to the portfolio's volatility.",
                f"Component VaR is the parametric (normal, zero-mean) VaR at "
                f"{_pct(confidence)} over {_days(h)}, split the same way.",
                "Concentration is measured on the invested part (cash excluded).",
            ],
            limitations=[
                "Risk shares are marginal, linear measures around today's weights: a large "
                "trade changes them.",
                "The concentration flags (single holding above 20%, sector above 40%, fewer "
                "than 5 effective holdings) are illustrative thresholds, not regulations.",
                "Sector labels come from the instrument master and can be coarse.",
            ],
        )

    def _beta_warning(self, book: Book, history: History) -> list[str]:
        missing = [p.instrument.symbol for p in book.positions if history.betas.get(p.key) is None]
        if not missing:
            return []
        return [
            f"No beta to the benchmark for {', '.join(missing)} (benchmark history missing or "
            "too short): market scenarios assume beta = 1 for them."
        ]

    @staticmethod
    def _method_headline(method: MethodResult) -> str:
        return "; ".join(
            f"{_pct(e.confidence, 1)} VaR {inr(e.var_amount)}" for e in method.estimates
        )

    @staticmethod
    def _report_headline(report: RiskReport) -> str:
        level = 0.95 if 0.95 in report.confidence_levels else report.confidence_levels[-1]
        parts = []
        for method in report.methods:
            estimate = next(e for e in method.estimates if e.confidence == level)
            label = {"historical": "Hist", "parametric": "Param", "monte_carlo": "MC"}[
                method.method
            ]
            parts.append(f"{label} {inr(estimate.var_amount)}")
        return f"{_pct(level, 1)} {report.horizon_days}-day VaR: " + ", ".join(parts)

    def latest(self, portfolio_id: uuid.UUID) -> RiskReport:
        portfolio = self._portfolio(portfolio_id)
        row = risk_repo.latest_of_type(
            self.session, portfolio.id, RiskAnalysisType.RISK_DECOMPOSITION
        )
        if row is None:
            raise NotFoundError("No VaR run for this portfolio yet", code="NO_RISK_RUN")
        return RiskReport.model_validate(row.result)

    # --- stress ---------------------------------------------------------------------------------

    def scenario_library(
        self, portfolio_id: uuid.UUID, price_source: str | None = None
    ) -> ScenarioLibrary:
        book = self._book(portfolio_id, price_source)
        library = [
            _scenario_out(s, "price")
            for s in stress_engine.builtin_scenarios(book.positions[0].instrument.symbol)
        ]
        library.append(
            ScenarioOut(
                key=HISTORICAL_KEY,
                name="Worst historical window",
                description="Replays the worst h-day stretch for today's portfolio in the "
                "lookback window, using each holding's actual return over those days.",
                kind="historical",
                beta_scaled=False,
            )
        )
        library += [
            ScenarioOut(
                key=key,
                name=name,
                description=description,
                kind="risk_model",
            )
            for key, name, description in _MODEL_STRESSES
        ]
        return ScenarioLibrary(
            scenarios=library,
            sectors=sorted({p.instrument.sector or "Unclassified" for p in book.positions}),
            symbols=[p.instrument.symbol for p in book.positions],
            all_sectors=risk_repo.all_sectors(self.session),
        )

    def stress(self, portfolio_id: uuid.UUID, request: StressRequest) -> StressReport:
        book = self._book(portfolio_id, request.price_source)
        h = request.horizon_days
        builtin = {
            s.key: s for s in stress_engine.builtin_scenarios(book.positions[0].instrument.symbol)
        }
        known = set(builtin) | {HISTORICAL_KEY, *MODEL_STRESS_KEYS}
        unknown = [k for k in request.scenario_keys if k not in known]
        if unknown:
            raise DomainValidationError(
                f"Unknown scenario(s): {', '.join(unknown)}",
                code="UNKNOWN_SCENARIO",
                details={"known": sorted(known)},
            )
        keys = request.scenario_keys or ([] if request.custom else [*builtin, HISTORICAL_KEY])
        wants_model = (
            [k for k in MODEL_STRESS_KEYS if k in keys]
            if request.scenario_keys
            else ([] if request.custom else list(MODEL_STRESS_KEYS))
        )

        history: History | None = None
        history_error: str | None = None
        try:
            history = self._history(book, request.lookback_days)
        except InsufficientDataError as err:
            history_error = err.message

        exposures = [
            stress_engine.Exposure(
                key=p.key,
                symbol=p.instrument.symbol,
                sector=p.instrument.sector,
                value=p.market_value,
                beta=history.betas.get(p.key) if history else None,
            )
            for p in book.positions
        ]
        scenarios: list[tuple[stress_engine.Scenario, str, list[str]]] = []
        unavailable: list[str] = []
        for key in keys:
            if key == HISTORICAL_KEY:
                if history is None:
                    unavailable.append(f"Worst historical window: {history_error}")
                    continue
                scenarios.append((self._historical_scenario(book, history, h), "historical", []))
            elif key in builtin:
                scenarios.append((builtin[key], "price", []))
        held_symbols = {p.instrument.symbol for p in book.positions}
        held_sectors = {p.instrument.sector for p in book.positions}
        for i, custom in enumerate(request.custom, start=1):
            scenarios.append(
                (
                    _custom_scenario(i, custom),
                    "price",
                    _custom_notes(custom, held_symbols, held_sectors),
                )
            )

        results = []
        for scenario, kind, notes in scenarios:
            outcome = stress_engine.apply_scenario(exposures, scenario, book.cash)
            if outcome.beta_assumed:
                notes = [
                    *notes,
                    f"Beta = 1 assumed for {', '.join(outcome.beta_assumed)} (no benchmark "
                    "beta available).",
                ]
            if scenario.illustrative:
                notes = [
                    *notes,
                    "Uses an illustrative sector sensitivity table: a teaching device, not an "
                    "estimate.",
                ]
            results.append(
                StressResultOut(
                    scenario=_scenario_out(scenario, kind),
                    total_value_before=_rupees(outcome.total_value_before),
                    pnl=_rupees(outcome.pnl),
                    pnl_pct=outcome.pnl_pct,
                    total_value_after=_rupees(outcome.total_value_after),
                    lines=[
                        StressLineOut(
                            symbol=line.symbol,
                            sector=line.sector,
                            value_before=_rupees(line.value_before),
                            shock=line.shock,
                            rule=line.rule,
                            pnl=line.pnl,
                            value_after=_rupees(line.value_after),
                        )
                        for line in outcome.lines
                    ],
                    notes=notes,
                )
            )

        model_stresses: list[ModelStressOut] = []
        if wants_model:
            if history is None:
                unavailable += [f"{name}: {history_error}" for key, name, _ in _MODEL_STRESSES]
            else:
                model_stresses = self._model_stresses(book, history, h, wants_model)

        created = self.now()
        run_id = uuid.uuid4()
        warnings = list(book.warnings)
        if history is not None:
            warnings += self._beta_warning(book, history)
        report = StressReport(
            run_id=run_id,
            portfolio_id=book.portfolio.id,
            created_at=created,
            price_source=book.source,
            prices_synthetic=book.synthetic,
            as_of=book.as_of,
            total_value=_rupees(book.total_value),
            cash=_rupees(book.cash),
            results=results,
            risk_model_stresses=model_stresses,
            unavailable=unavailable,
            warnings=warnings,
            assumptions=STRESS_ASSUMPTIONS,
            limitations=STRESS_LIMITATIONS,
        )
        worst = min(results, key=lambda r: r.pnl, default=None)
        headline = (
            f"{len(results)} scenario(s); worst: {worst.scenario.name} {inr(worst.pnl)} "
            f"({_pct(worst.pnl_pct, 1)})"
            if worst
            else f"{len(model_stresses)} risk-model stress(es)"
        )
        row = self._row(
            book.portfolio.id,
            RiskAnalysisType.STRESS_TEST,
            "Instantaneous revaluation of current holdings (linear, no probability)",
            None,
            h,
            history,
            {
                "request": request.model_dump(mode="json"),
                "price_source": book.source,
                "as_of": book.as_of.isoformat(),
                "headline": headline,
            },
            report.model_dump(mode="json"),
            STRESS_ASSUMPTIONS,
            STRESS_LIMITATIONS,
            created,
            run_id,
        )
        risk_repo.add_runs(self.session, [row])
        self._audit("risk.stress", book.portfolio.id, run_id, {"headline": headline})
        self.session.commit()
        return report

    def _historical_scenario(self, book: Book, history: History, h: int) -> stress_engine.Scenario:
        weights = book.weights()
        window = var_engine.horizon_asset_returns(history.returns, h)
        outcomes = var_engine.portfolio_returns(window, weights)
        end = outcomes.idxmin()
        position = history.returns.index.get_loc(end)
        start = pd.Timestamp(history.returns.index[int(position) - h + 1]).date()
        end_day = pd.Timestamp(end).date()
        symbols = {p.key: p.instrument.symbol for p in book.positions}
        span = f"{start}" if h == 1 else f"{start} to {end_day}"
        return stress_engine.Scenario(
            key=HISTORICAL_KEY,
            name=f"Worst {_days(h)} in the window ({span})",
            description=(
                f"Each holding moves by its actual compounded return over {span}, the worst "
                f"{_days(h)} for today's portfolio in {history.window}."
            ),
            symbol_shocks={
                symbols[key]: round(float(value), 8) for key, value in window.loc[end].items()
            },
            beta_scaled=False,
        )

    def _model_stresses(
        self, book: Book, history: History, h: int, keys: list[str]
    ) -> list[ModelStressOut]:
        weights = book.weights()
        confidence = 0.95
        z = var_engine.z_score(confidence) * math.sqrt(h)
        _, sigma = var_engine.portfolio_moments(history.mean, history.covariance, weights)
        base = _times(book.total_value, z * sigma)
        stressed_sigma = {
            "volatility_x2": 2 * sigma,
            "correlation_one": decomp.correlation_stressed_sigma(history.covariance, weights),
        }
        out = []
        for key, name, description in _MODEL_STRESSES:
            if key not in keys:
                continue
            stressed = _times(book.total_value, z * stressed_sigma[key])
            out.append(
                ModelStressOut(
                    key=key,
                    name=name,
                    description=description,
                    confidence=confidence,
                    horizon_days=h,
                    base_var_amount=base,
                    stressed_var_amount=stressed,
                    change_pct=float(stressed / base - 1) if base > 0 else 0.0,
                )
            )
        return out

    # --- stored runs ----------------------------------------------------------------------------

    def _row(
        self,
        portfolio_id: uuid.UUID,
        analysis_type: RiskAnalysisType,
        model: str,
        confidence: float | None,
        horizon: int,
        history: History | None,
        parameters: dict[str, Any],
        result: dict[str, Any],
        assumptions: list[str],
        limitations: list[str],
        created: datetime,
        run_id: uuid.UUID,
    ) -> RiskAnalysisResult:
        return RiskAnalysisResult(
            id=run_id,
            portfolio_id=portfolio_id,
            analysis_type=analysis_type,
            model=model[:100],
            confidence_level=Decimal(str(confidence)) if confidence is not None else None,
            horizon_days=horizon,
            data_start=history.start if history else None,
            data_end=history.end if history else None,
            parameters=parameters,
            result=result,
            assumptions=assumptions,
            limitations=limitations,
            status=RunStatus.COMPLETED,
            created_by_id=self.user.id,
            created_at=created,
        )

    def _audit(
        self,
        action: str,
        portfolio_id: uuid.UUID,
        run_id: uuid.UUID,
        details: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action=action,
                entity_type="portfolio",
                entity_id=str(portfolio_id),
                details={"run_id": str(run_id), **details},
                request_id=request_id_ctx.get(),
            )
        )

    def runs(self, portfolio_id: uuid.UUID, limit: int = 20) -> list[RiskRunSummary]:
        portfolio = self._portfolio(portfolio_id)
        return [
            _summary(row)
            for row in risk_repo.list_runs(self.session, portfolio.id, REPORT_TYPES, limit)
        ]

    def run(self, portfolio_id: uuid.UUID, run_id: uuid.UUID) -> RiskRunOut:
        row = self._stored(portfolio_id, run_id)
        return RiskRunOut(
            **_summary(row).model_dump(),
            parameters=row.parameters,
            result=row.result,
            assumptions=row.assumptions,
            limitations=row.limitations,
            status=row.status.value,
            error_message=row.error_message,
        )

    def _stored(self, portfolio_id: uuid.UUID, run_id: uuid.UUID) -> RiskAnalysisResult:
        portfolio = self._portfolio(portfolio_id)
        row = risk_repo.get_run(self.session, portfolio.id, run_id)
        if row is None:
            raise NotFoundError("Risk run not found", code="RISK_RUN_NOT_FOUND")
        return row

    def export(
        self, portfolio_id: uuid.UUID, run_id: uuid.UUID, fmt: str
    ) -> tuple[str, str, bytes]:
        """(filename, media type, content) of a stored run as JSON or CSV."""
        row = self._stored(portfolio_id, run_id)
        stamp = row.created_at.astimezone(IST).strftime("%Y%m%d-%H%M")
        name = f"risk-{row.analysis_type.value.lower().replace('_', '-')}-{stamp}"
        if fmt == "json":
            document = {
                "id": str(row.id),
                "analysis_type": row.analysis_type.value,
                "model": row.model,
                "created_at": row.created_at.isoformat(),
                "data_start": row.data_start.isoformat() if row.data_start else None,
                "data_end": row.data_end.isoformat() if row.data_end else None,
                "parameters": row.parameters,
                "assumptions": row.assumptions,
                "limitations": row.limitations,
                "result": row.result,
            }
            body = json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8")
            return f"{name}.json", "application/json", body
        return f"{name}.csv", "text/csv; charset=utf-8", _csv(row).encode("utf-8-sig")


# --- module helpers ---------------------------------------------------------------------------

_MODEL_STRESSES = [
    (
        "volatility_x2",
        "Volatility doubles",
        "Every holding's volatility doubles with correlations unchanged (a high-volatility "
        "regime). Shows the parametric 95% VaR before and after.",
    ),
    (
        "correlation_one",
        "Correlations go to 1",
        "Diversification disappears: every pair moves together, as tends to happen in a crash. "
        "Shows the parametric 95% VaR before and after.",
    ),
]


def _scenario_out(scenario: stress_engine.Scenario, kind: str) -> ScenarioOut:
    return ScenarioOut(
        key=scenario.key,
        name=scenario.name,
        description=scenario.description,
        kind=kind,
        market_shock=scenario.market_shock,
        sector_shocks=dict(scenario.sector_shocks),
        symbol_shocks=dict(scenario.symbol_shocks),
        beta_scaled=scenario.beta_scaled,
        illustrative=scenario.illustrative,
    )


def _custom_scenario(index: int, custom: CustomScenario) -> stress_engine.Scenario:
    parts = []
    if custom.market_shock is not None:
        parts.append(
            f"market {custom.market_shock:+.1%}" + (" x beta" if custom.beta_scaled else "")
        )
    parts += [f"{k} {v:+.1%}" for k, v in custom.sector_shocks.items()]
    parts += [f"{k} {v:+.1%}" for k, v in custom.symbol_shocks.items()]
    return stress_engine.Scenario(
        key=f"custom_{index}",
        name=custom.name,
        description=custom.description or "Custom: " + (", ".join(parts) or "no shocks"),
        market_shock=custom.market_shock,
        sector_shocks=custom.sector_shocks,
        symbol_shocks={k.upper(): v for k, v in custom.symbol_shocks.items()},
        beta_scaled=custom.beta_scaled,
    )


def _custom_notes(custom: CustomScenario, symbols: set[str], sectors: set[str | None]) -> list[str]:
    notes = []
    stray_symbols = [s for s in custom.symbol_shocks if s.upper() not in symbols]
    stray_sectors = [s for s in custom.sector_shocks if s not in sectors]
    if stray_symbols:
        notes.append(f"Not held, so no effect: {', '.join(stray_symbols)}.")
    if stray_sectors:
        notes.append(f"No holding in sector(s): {', '.join(stray_sectors)}.")
    return notes


def _summary(row: RiskAnalysisResult) -> RiskRunSummary:
    return RiskRunSummary(
        id=row.id,
        analysis_type=row.analysis_type,
        model=row.model,
        confidence_level=float(row.confidence_level) if row.confidence_level is not None else None,
        horizon_days=row.horizon_days,
        data_start=row.data_start,
        data_end=row.data_end,
        created_at=row.created_at,
        headline=str(row.parameters.get("headline", "")),
    )


def _csv(row: RiskAnalysisResult) -> str:
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow(["Mini-Aladdin risk run"])
    out.writerow(["Type", row.analysis_type.value])
    out.writerow(["Model", row.model])
    out.writerow(["Created", row.created_at.isoformat()])
    out.writerow(["Data", row.data_start or "", row.data_end or ""])
    out.writerow(["Horizon (trading days)", row.horizon_days or ""])
    result = row.result
    for key in ("as_of", "price_source", "total_value", "cash"):
        if key in result:
            out.writerow([key.replace("_", " ").capitalize(), result[key]])
    if result.get("prices_synthetic"):
        out.writerow(["WARNING", "Synthetic demo prices: illustrative only"])
    out.writerow([])

    if row.analysis_type == RiskAnalysisType.RISK_DECOMPOSITION:
        out.writerow(["VaR and CVaR (losses, positive)"])
        out.writerow(
            ["Method", "Model", "Confidence", "VaR %", "VaR INR", "CVaR %", "CVaR INR", "Tail n"]
        )
        for method in result["methods"]:
            for e in method["estimates"]:
                out.writerow(
                    [
                        method["method"],
                        method["model"],
                        e["confidence"],
                        e["var"],
                        e["var_amount"],
                        e["cvar"],
                        e["cvar_amount"],
                        e["tail_count"],
                    ]
                )
        d = result["decomposition"]
        out.writerow([])
        out.writerow(["Risk decomposition", f"confidence {d['confidence']}"])
        out.writerow(
            [
                "Symbol",
                "Sector",
                "Market value",
                "Weight",
                "Annual volatility",
                "Beta",
                "Risk share",
                "Component VaR INR",
                "Standalone VaR INR",
            ]
        )
        for a in d["assets"]:
            out.writerow(
                [
                    a["symbol"],
                    a["sector"] or "",
                    a["market_value"],
                    a["weight"],
                    a["volatility"],
                    "" if a["beta"] is None else a["beta"],
                    a["risk_share"],
                    a["component_var_amount"],
                    a["standalone_var_amount"],
                ]
            )
        out.writerow(["Diversification ratio", d["diversification_ratio"]])
        for flag in d["concentration"]["flags"]:
            out.writerow(["Concentration flag", flag])
    elif row.analysis_type == RiskAnalysisType.STRESS_TEST:
        out.writerow(["Scenario", "Symbol", "Sector", "Value before", "Shock", "Rule", "P&L"])
        for r in result["results"]:
            for line in r["lines"]:
                out.writerow(
                    [
                        r["scenario"]["name"],
                        line["symbol"],
                        line["sector"] or "",
                        line["value_before"],
                        line["shock"],
                        line["rule"],
                        line["pnl"],
                    ]
                )
            out.writerow(
                [r["scenario"]["name"], "TOTAL", "", r["total_value_before"], "", "", r["pnl"]]
            )
        for m in result["risk_model_stresses"]:
            out.writerow(
                [
                    m["name"],
                    "Parametric VaR before / after",
                    "",
                    m["base_var_amount"],
                    "",
                    "",
                    m["stressed_var_amount"],
                ]
            )
    else:
        out.writerow(["Confidence", "VaR %", "VaR INR", "CVaR %", "CVaR INR"])
        for e in result.get("estimates", []):
            out.writerow([e["confidence"], e["var"], e["var_amount"], e["cvar"], e["cvar_amount"]])

    out.writerow([])
    out.writerow(["Assumptions"])
    for line in row.assumptions:
        out.writerow(["", line])
    out.writerow(["Limitations"])
    for line in row.limitations:
        out.writerow(["", line])
    return buffer.getvalue()

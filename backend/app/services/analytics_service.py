"""Valuation and performance analytics for one portfolio.

Pipeline (all derived from stored data, nothing persisted on a read):

    ledger events ─┐
    stored closes ─┼─► valuation engine ─► daily values, flows, P&L per holding
    trading days ──┘            │
                                ▼
          time-weighted daily returns ─► performance engine ─► metrics, series, tables
          benchmark index returns ────┘

Every statistic that cannot be computed honestly (too few observations, under a year for CAGR,
no benchmark history) is returned as `null` with the reason, never as a made-up number.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DomainValidationError, InsufficientDataError, NotFoundError
from app.engines.analytics import performance as perf
from app.engines.analytics.performance import InsufficientHistoryError
from app.engines.market_data.calendar import IST
from app.engines.portfolio.ledger import ZERO, LedgerEvent, replay
from app.engines.portfolio.valuation import (
    CASH_BUCKET,
    DayValuation,
    PriceBook,
    events_after,
    value_daily,
)
from app.models import Instrument, Portfolio, PortfolioSnapshot, User
from app.models.enums import PortfolioStatus
from app.providers.registry import ProviderRegistry
from app.repositories import analytics_repository as analytics_repo
from app.repositories import portfolio_repository as repo
from app.schemas.analytics import (
    Allocation,
    AllocationSlice,
    Assumptions,
    ContributionOut,
    CorrelationReport,
    DrawdownOut,
    MetricKind,
    MetricOut,
    PerformanceReport,
    PeriodReturnOut,
    SeriesPoint,
    SnapshotRebuild,
)

MONEY_STEP = Decimal("0.0001")
# Prices from slightly before the first trade let a holiday-dated trade be marked.
PRICE_LOOKBACK = timedelta(days=15)
ASSET_CLASS_LABELS = {
    "EQUITY": "Equity",
    "ETF": "ETF",
    "MUTUAL_FUND": "Mutual fund",
    "INDEX": "Index",
}

NOTES = [
    "Time-weighted return (TWR) chains daily returns r = (V_t - F_t) / V_{t-1} - 1, where F_t "
    "is the day's deposits minus withdrawals, assumed to arrive at the close. On the first day, "
    "or when a deposit exceeds the existing value, the flow is treated as arriving at the start "
    "of the day instead: r = V_t / (V_{t-1} + F_t) - 1. TWR measures the investments, "
    "independent of when money was added or taken out.",
    "Money-weighted return (MWRR) is the rate that makes the net present value of all deposits, "
    "withdrawals and the final value zero (XIRR, actual/365). It measures the investor's "
    "experience, including the timing of their deposits. Not annualised for spans under a year.",
    "Holdings are marked at the stored traded close; dividends are counted once, as cash. "
    "Closes are assumed split-adjusted (as Yahoo publishes them), so pre-split quantities are "
    "converted to post-split units.",
    "Index benchmarks such as NIFTY 50 are price indices and exclude dividends, so a portfolio "
    "that receives dividends has a small built-in edge over them (a total-return index would "
    "not).",
    "Annualisation: mean x P and standard deviation x sqrt(P), P = trading days per year. "
    "CAGR uses calendar time and is not reported for windows under one year.",
]


@dataclass
class ValuationRun:
    events: list[LedgerEvent]
    days: list[DayValuation]
    calendar_label: str
    benchmark_instrument_id: int | None
    instruments: dict[int, Instrument]


def compute_valuation(
    session: Session, portfolio: Portfolio, source: str, settings: Settings, today: date
) -> ValuationRun:
    events = repo.ledger_events(session, portfolio.id)
    if not events:
        raise InsufficientDataError(
            "This portfolio has no transactions yet", code="NO_TRANSACTIONS"
        )
    inception = min(e.trade_date for e in events)
    instrument_ids = sorted({e.instrument_id for e in events if e.instrument_id is not None})

    benchmark_id = portfolio.benchmark.instrument_id if portfolio.benchmark else None
    calendar: list[date] = []
    label = ""
    if benchmark_id is not None:
        calendar = analytics_repo.trading_days(session, benchmark_id, source, inception, today)
        assert portfolio.benchmark is not None
        label = f"{portfolio.benchmark.code} trading days ({source})"
    if not calendar:
        calendar = analytics_repo.any_trading_days(
            session, instrument_ids, source, inception, today
        )
        label = "dates with a stored close for any holding (benchmark history not available)"
    if not calendar:
        raise InsufficientDataError(
            f"No stored {source} prices from {inception} onwards. Sync the benchmark and your "
            "holdings under Market data first.",
            code="NO_PRICE_HISTORY",
        )
    book = PriceBook(
        analytics_repo.closes(session, instrument_ids, source, inception - PRICE_LOOKBACK, today)
    )
    days = value_daily(events, calendar, book, max_stale_days=settings.valuation_max_stale_days)
    return ValuationRun(
        events=events,
        days=days,
        calendar_label=label,
        benchmark_instrument_id=benchmark_id,
        instruments=repo.instruments_by_id(session, instrument_ids),
    )


def build_snapshots(
    session: Session, portfolio: Portfolio, source: str, settings: Settings, today: date
) -> SnapshotRebuild:
    """Rewrite the stored end-of-day valuation series (a projection, like holdings)."""
    run = compute_valuation(session, portfolio, source, settings, today)
    rows = []
    for day in run.days:
        known_mv = sum((m.market_value or ZERO for m in day.positions.values()), ZERO)
        rows.append(
            PortfolioSnapshot(
                portfolio_id=portfolio.id,
                snapshot_date=day.day,
                market_value=known_mv.quantize(MONEY_STEP),
                cash_balance=day.cash.quantize(MONEY_STEP),
                total_value=(day.cash + known_mv).quantize(MONEY_STEP),
                net_external_flow=day.external_flow.quantize(MONEY_STEP),
                invested_capital=day.net_contributions.quantize(MONEY_STEP),
                is_complete=day.is_complete,
                price_source=source,
                details={
                    "missing": [run.instruments[i].symbol for i in day.missing],
                    "stale": [run.instruments[i].symbol for i in day.stale],
                    "daily_return": day.daily_return,
                },
            )
        )
    analytics_repo.replace_snapshots(session, portfolio.id, rows)
    return SnapshotRebuild(
        portfolio_id=portfolio.id,
        price_source=source,
        snapshots=len(rows),
        first_date=run.days[0].day if run.days else None,
        last_date=run.days[-1].day if run.days else None,
        incomplete_days=sum(1 for d in run.days if not d.is_complete),
    )


def active_portfolios(session: Session) -> list[Portfolio]:
    return list(
        session.scalars(select(Portfolio).where(Portfolio.status == PortfolioStatus.ACTIVE))
    )


def _finite(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _metric(
    key: str,
    label: str,
    kind: MetricKind,
    description: str,
    compute: Callable[[], float],
    *,
    annualised: bool = False,
) -> MetricOut:
    try:
        value: float | None = compute()
        reason = None
    except InsufficientHistoryError as err:
        value, reason = None, str(err)
    if value is not None and not math.isfinite(value):
        value, reason = None, "Not a finite number for this data"
    return MetricOut(
        key=key,
        label=label,
        value=value,
        kind=kind,
        annualised=annualised,
        unavailable_reason=reason,
        description=description,
    )


def _series(points: list[tuple[date, float]]) -> pd.Series:
    return pd.Series(
        [v for _, v in points],
        index=pd.DatetimeIndex([pd.Timestamp(d) for d, _ in points]),
        dtype=float,
    )


def _by_date(series: pd.Series) -> dict[date, float | None]:
    return {pd.Timestamp(i).date(): _finite(float(v)) for i, v in series.items()}


class AnalyticsService:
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

    def today_ist(self) -> date:
        return self.now().astimezone(IST).date()

    def _portfolio(self, portfolio_id: uuid.UUID) -> Portfolio:
        portfolio = repo.get_owned_portfolio(self.session, portfolio_id, self.user.id)
        if portfolio is None:
            raise NotFoundError("Portfolio not found", code="PORTFOLIO_NOT_FOUND")
        return portfolio

    # --- snapshots ------------------------------------------------------------------------------

    def rebuild_snapshots(
        self, portfolio_id: uuid.UUID, price_source: str | None = None
    ) -> SnapshotRebuild:
        portfolio = self._portfolio(portfolio_id)
        provider = self.registry.get(price_source)
        result = build_snapshots(
            self.session, portfolio, provider.name, self.settings, self.today_ist()
        )
        self.session.commit()
        return result

    # --- performance ----------------------------------------------------------------------------

    def performance(
        self,
        portfolio_id: uuid.UUID,
        *,
        price_source: str | None = None,
        start: date | None = None,
        end: date | None = None,
        risk_free_rate: float | None = None,
        rolling_window: int | None = None,
    ) -> PerformanceReport:
        portfolio = self._portfolio(portfolio_id)
        provider = self.registry.get(price_source)
        source = provider.name
        s = self.settings
        rf = s.risk_free_rate_annual if risk_free_rate is None else risk_free_rate
        periods = s.trading_days_per_year
        min_obs = s.analytics_min_observations
        window = rolling_window or s.analytics_rolling_window
        if start and end and start > end:
            raise DomainValidationError("Start date is after end date", code="INVALID_WINDOW")

        run = compute_valuation(self.session, portfolio, source, s, self.today_ist())
        in_window = [
            d
            for d in run.days
            if (start is None or d.day >= start) and (end is None or d.day <= end)
        ]
        complete = [d for d in in_window if d.is_complete]
        if not complete:
            raise InsufficientDataError(
                "No fully valued day in the selected window (prices missing)",
                code="NO_DATA_IN_WINDOW",
            )
        first_index = run.days.index(in_window[0])
        before = [d for d in run.days[:first_index] if d.is_complete]
        start_value = before[-1].total_value if before else ZERO
        assert start_value is not None
        last = complete[-1]
        assert last.total_value is not None
        window_days = [d for d in in_window if d.day <= last.day]

        # --- return series ---
        returns = _series(
            [(d.day, d.daily_return) for d in window_days if d.daily_return is not None]
        )
        bench_returns = self._benchmark_returns(run, source, window_days[0].day, last.day)
        if not before:
            # Window starts at inception: on day one the money only entered the market during
            # the day, so the benchmark's move from the *previous* close is not comparable.
            bench_returns = bench_returns[bench_returns.index > pd.Timestamp(window_days[0].day)]

        cumulative = _by_date(perf.cumulative_returns(returns)) if len(returns) else {}
        bench_cumulative = (
            _by_date(perf.cumulative_returns(bench_returns)) if len(bench_returns) else {}
        )
        if bench_cumulative and not before:
            bench_cumulative[window_days[0].day] = 0.0  # both lines start together at inception
        drawdowns = _by_date(perf.drawdown_series(returns)) if len(returns) else {}
        roll_vol = _by_date(perf.rolling_volatility(returns, window, periods))
        roll_sharpe = _by_date(perf.rolling_sharpe(returns, window, rf, periods))

        series = [
            SeriesPoint(
                date=d.day,
                total_value=_money(d.total_value),
                cash=d.cash.quantize(MONEY_STEP),
                market_value=_money(d.market_value),
                net_contributions=d.net_contributions.quantize(MONEY_STEP),
                external_flow=d.external_flow.quantize(MONEY_STEP),
                daily_return=d.daily_return,
                log_return=math.log1p(d.daily_return)
                if d.daily_return is not None and d.daily_return > -1
                else None,
                cumulative_return=cumulative.get(d.day),
                benchmark_cumulative_return=bench_cumulative.get(d.day),
                drawdown=drawdowns.get(d.day),
                rolling_volatility=roll_vol.get(d.day),
                rolling_sharpe=roll_sharpe.get(d.day),
                is_complete=d.is_complete,
            )
            for d in window_days
        ]

        # --- money ---
        flows = sum((d.external_flow for d in window_days), ZERO)
        gain = last.total_value - start_value - flows

        # --- metrics ---
        span_start = window_days[0].day
        metrics = self._metrics(
            returns,
            bench_returns,
            rf,
            periods,
            min_obs,
            span_start,
            last.day,
            mwrr_flows=self._mwrr_flows(before[-1] if before else None, window_days, last),
        )
        try:
            mdd = perf.max_drawdown(returns)
            max_dd: DrawdownOut | None = DrawdownOut(
                depth=mdd.depth, peak=mdd.peak, trough=mdd.trough, recovered=mdd.recovered
            )
        except InsufficientHistoryError:
            max_dd = None

        monthly = self._period_table(returns, bench_returns, "M")
        annual = self._period_table(returns, bench_returns, "Y")
        contributions, residual = self._contributions(run, window_days, returns)

        return PerformanceReport(
            portfolio_id=portfolio.id,
            price_source=source,
            prices_synthetic=provider.info.is_synthetic,
            benchmark_code=portfolio.benchmark.code if portfolio.benchmark else None,
            benchmark_name=portfolio.benchmark.name if portfolio.benchmark else None,
            start=span_start,
            end=last.day,
            observations=len(returns),
            start_value=start_value.quantize(MONEY_STEP),
            end_value=last.total_value.quantize(MONEY_STEP),
            net_external_flows=flows.quantize(MONEY_STEP),
            investment_gain=gain.quantize(MONEY_STEP),
            metrics=metrics,
            max_drawdown=max_dd,
            series=series,
            monthly_returns=monthly,
            annual_returns=annual,
            contributions=contributions,
            contribution_residual=residual,
            allocation=self._allocation(run, last),
            warnings=self._warnings(
                run,
                provider.info.is_synthetic,
                window_days,
                bench_returns,
                s.valuation_max_stale_days,
            ),
            assumptions=Assumptions(
                risk_free_rate_annual=rf,
                periods_per_year=periods,
                min_observations=min_obs,
                rolling_window=window,
                max_stale_days=s.valuation_max_stale_days,
                calendar=run.calendar_label,
                notes=NOTES,
            ),
        )

    def _benchmark_returns(
        self, run: ValuationRun, source: str, first: date, last: date
    ) -> pd.Series:
        if run.benchmark_instrument_id is None:
            return pd.Series(dtype=float)
        bid = run.benchmark_instrument_id
        prices = analytics_repo.return_prices(
            self.session, [bid], source, first - PRICE_LOOKBACK, last
        )
        if prices.empty or bid not in prices:
            return pd.Series(dtype=float)
        returns = perf.simple_returns(prices[bid].dropna())
        lo, hi = pd.Timestamp(first), pd.Timestamp(last)
        return returns[(returns.index >= lo) & (returns.index <= hi)]

    @staticmethod
    def _mwrr_flows(
        before: DayValuation | None, window_days: list[DayValuation], last: DayValuation
    ) -> list[tuple[date, float]]:
        """Investor's view: money in is negative, money out and the final value positive."""
        flows: list[tuple[date, float]] = []
        if before is not None and before.total_value:
            flows.append((before.day, -float(before.total_value)))
        flows += [(d.day, -float(d.external_flow)) for d in window_days if d.external_flow]
        assert last.total_value is not None
        flows.append((last.day, float(last.total_value)))
        return flows

    def _metrics(
        self,
        r: pd.Series,
        b: pd.Series,
        rf: float,
        periods: int,
        min_obs: int,
        start: date,
        end: date,
        *,
        mwrr_flows: list[tuple[date, float]],
    ) -> list[MetricOut]:
        def need_returns() -> None:
            if r.empty:
                raise InsufficientHistoryError("This metric", "at least one return", 0)

        def total() -> float:
            need_returns()
            return perf.total_return(r)

        def benchmark_total() -> float:
            if b.empty:
                raise InsufficientHistoryError("Benchmark return", "benchmark prices", "none")
            return perf.total_return(b)

        def mwrr() -> float:
            rate = perf.xirr(mwrr_flows)
            days = (mwrr_flows[-1][0] - mwrr_flows[0][0]).days
            return rate if days >= 365 else (1 + rate) ** (days / 365) - 1

        mwrr_span = (mwrr_flows[-1][0] - mwrr_flows[0][0]).days

        def calmar() -> float:
            return perf.calmar_ratio(perf.cagr(r, start, end), perf.max_drawdown(r).depth)

        def max_dd() -> float:
            return perf.max_drawdown(r).depth

        return [
            _metric(
                "twr",
                "Time-weighted return",
                "percent",
                "Compounded daily returns with deposits and withdrawals removed.",
                total,
            ),
            _metric(
                "mwrr",
                "Money-weighted return" + ("" if mwrr_span >= 365 else " (period)"),
                "percent",
                "IRR of your deposits, withdrawals and final value (XIRR).",
                mwrr,
                annualised=mwrr_span >= 365,
            ),
            _metric(
                "cagr",
                "CAGR",
                "percent",
                "Constant yearly growth rate giving the same TWR (calendar time).",
                lambda: perf.cagr(r, start, end),
                annualised=True,
            ),
            _metric(
                "benchmark_return",
                "Benchmark return",
                "percent",
                "Price return of the benchmark index over the same days.",
                benchmark_total,
            ),
            _metric(
                "volatility",
                "Volatility",
                "percent",
                "Standard deviation of daily returns x sqrt(P).",
                lambda: perf.annualised_volatility(r, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "downside_deviation",
                "Downside deviation",
                "percent",
                "Volatility of returns below the risk-free rate only.",
                lambda: perf.downside_deviation(
                    r, perf.per_period_rate(rf, periods), periods, min_obs=min_obs
                ),
                annualised=True,
            ),
            _metric(
                "sharpe",
                "Sharpe ratio",
                "ratio",
                "Excess return over the risk-free rate per unit of volatility.",
                lambda: perf.sharpe_ratio(r, rf, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "sortino",
                "Sortino ratio",
                "ratio",
                "Excess return per unit of downside deviation.",
                lambda: perf.sortino_ratio(r, rf, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "max_drawdown",
                "Maximum drawdown",
                "percent",
                "Worst fall from a previous high (time-weighted).",
                max_dd,
            ),
            _metric(
                "average_drawdown",
                "Average drawdown",
                "percent",
                "Mean depth of the separate falls from a high.",
                lambda: perf.average_drawdown(r),
            ),
            _metric(
                "calmar",
                "Calmar ratio",
                "ratio",
                "CAGR divided by the maximum drawdown.",
                calmar,
                annualised=True,
            ),
            _metric(
                "beta",
                "Beta",
                "ratio",
                "Sensitivity to the benchmark: cov(rp, rb) / var(rb).",
                lambda: perf.beta(r, b, min_obs=min_obs),
            ),
            _metric(
                "alpha",
                "Alpha (active return)",
                "percent",
                "Annualised mean of (portfolio - benchmark) daily returns.",
                lambda: perf.active_return(r, b, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "jensens_alpha",
                "Jensen's alpha",
                "percent",
                "Return beyond what CAPM predicts for the beta taken.",
                lambda: perf.jensens_alpha(r, b, rf, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "tracking_error",
                "Tracking error",
                "percent",
                "Volatility of the daily return difference vs the benchmark.",
                lambda: perf.tracking_error(r, b, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "information_ratio",
                "Information ratio",
                "ratio",
                "Active return per unit of tracking error.",
                lambda: perf.information_ratio(r, b, periods, min_obs=min_obs),
                annualised=True,
            ),
            _metric(
                "treynor",
                "Treynor ratio",
                "ratio",
                "Excess return per unit of beta (market risk).",
                lambda: perf.treynor_ratio(r, b, rf, periods, min_obs=min_obs),
                annualised=True,
            ),
        ]

    @staticmethod
    def _period_table(r: pd.Series, b: pd.Series, freq: str) -> list[PeriodReturnOut]:
        bench = {p.period: p for p in perf.period_returns(b, freq)}
        rows = []
        for p in perf.period_returns(r, freq):
            match = bench.get(p.period)
            rows.append(
                PeriodReturnOut(
                    period=p.period,
                    start=p.start,
                    end=p.end,
                    portfolio=p.value,
                    benchmark=match.value if match else None,
                    observations=p.observations,
                    partial=p.partial,
                )
            )
        return rows

    @staticmethod
    def _contributions(
        run: ValuationRun, window_days: list[DayValuation], returns: pd.Series
    ) -> tuple[list[ContributionOut], float | None]:
        pnl: dict[int, Decimal] = defaultdict(lambda: ZERO)
        contribution: dict[int, float] = defaultdict(float)
        for day in window_days:
            for iid, amount in day.pnl.items():
                pnl[iid] += amount
                if day.capital_base and day.daily_return is not None:
                    contribution[iid] += float(amount / day.capital_base)
        rows = []
        for iid, amount in pnl.items():
            if iid == CASH_BUCKET:
                symbol, name, sector = "CASH", "Charges on deposits / withdrawals", None
            else:
                inst = run.instruments[iid]
                symbol, name, sector = inst.symbol, inst.name, inst.sector
            rows.append(
                ContributionOut(
                    symbol=symbol,
                    name=name,
                    sector=sector,
                    pnl=amount.quantize(MONEY_STEP),
                    contribution=contribution[iid],
                )
            )
        rows.sort(key=lambda c: c.contribution, reverse=True)
        residual = perf.total_return(returns) - sum(contribution.values()) if len(returns) else None
        return rows, residual

    @staticmethod
    def _allocation(run: ValuationRun, day: DayValuation) -> Allocation | None:
        total = day.total_value
        if total is None or total <= 0:
            return None

        def slices(groups: dict[str, Decimal]) -> list[AllocationSlice]:
            return sorted(
                (
                    AllocationSlice(label=k, value=v.quantize(MONEY_STEP), weight=float(v / total))
                    for k, v in groups.items()
                    if v
                ),
                key=lambda s: s.value,
                reverse=True,
            )

        asset: dict[str, Decimal] = defaultdict(lambda: ZERO)
        sector: dict[str, Decimal] = defaultdict(lambda: ZERO)
        holding: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for iid, mark in day.positions.items():
            if mark.market_value is None:
                continue
            inst = run.instruments[iid]
            asset[
                ASSET_CLASS_LABELS.get(inst.instrument_type.value, inst.instrument_type.value)
            ] += mark.market_value
            sector[inst.sector or "Unclassified"] += mark.market_value
            holding[inst.symbol] += mark.market_value
        for groups in (asset, sector, holding):
            groups["Cash"] += day.cash
        return Allocation(
            as_of=day.day,
            by_asset_class=slices(asset),
            by_sector=slices(sector),
            by_holding=slices(holding),
        )

    @staticmethod
    def _warnings(
        run: ValuationRun,
        synthetic: bool,
        window_days: list[DayValuation],
        bench_returns: pd.Series,
        max_stale_days: int,
    ) -> list[str]:
        warnings: list[str] = []
        if synthetic:
            warnings.append(
                "Valued with SYNTHETIC demo prices: the numbers illustrate the method only."
            )
        incomplete = [d for d in window_days if not d.is_complete]
        if incomplete:
            symbols = sorted({run.instruments[i].symbol for d in incomplete for i in d.missing})
            warnings.append(
                f"{len(incomplete)} day(s) could not be valued (no recent close for "
                f"{', '.join(symbols)}); returns are measured across those gaps."
            )
        stale_days = sum(1 for d in window_days if d.stale)
        if stale_days:
            warnings.append(
                f"On {stale_days} day(s) at least one holding was marked at an earlier close "
                f"(at most {max_stale_days} trading days old: a holiday or a provider gap)."
            )
        later = events_after(run.events, run.days[-1].day)
        if later:
            warnings.append(
                f"{later} transaction(s) dated after the last stored price "
                f"({run.days[-1].day}) are not in the series yet. Sync prices to include them."
            )
        if run.benchmark_instrument_id is None:
            warnings.append("No benchmark set: beta, alpha and relative metrics are unavailable.")
        elif bench_returns.empty:
            warnings.append(
                "No stored benchmark prices for this window: sync the benchmark under Market "
                "data to compare."
            )
        return warnings

    # --- correlation ----------------------------------------------------------------------------

    def correlation(
        self,
        portfolio_id: uuid.UUID,
        *,
        price_source: str | None = None,
        lookback_days: int = 365,
    ) -> CorrelationReport:
        portfolio = self._portfolio(portfolio_id)
        provider = self.registry.get(price_source)
        state = replay(repo.ledger_events(self.session, portfolio.id))
        open_ids = sorted(i for i, p in state.positions.items() if p.is_open)
        if len(open_ids) < 2:
            raise InsufficientDataError(
                "Correlation needs at least two open holdings", code="TOO_FEW_HOLDINGS"
            )
        instruments = repo.instruments_by_id(self.session, open_ids)
        today = self.today_ist()
        prices = analytics_repo.return_prices(
            self.session, open_ids, provider.name, today - timedelta(days=lookback_days), today
        )
        returns = (prices / prices.shift(1) - 1).iloc[1:] if len(prices) else prices
        min_obs = self.settings.analytics_min_observations
        usable = [c for c in returns.columns if returns[c].notna().sum() >= min_obs]
        excluded = sorted(instruments[i].symbol for i in open_ids if i not in usable)
        if len(usable) < 2:
            raise InsufficientDataError(
                f"Fewer than two holdings have {min_obs}+ daily returns in the last "
                f"{lookback_days} days. Sync their prices under Market data.",
                code="INSUFFICIENT_HISTORY",
                details={"excluded": excluded},
            )
        frame = returns[usable]
        periods = self.settings.trading_days_per_year
        try:
            cov = perf.covariance_matrix(frame, periods, min_obs=min_obs)
            corr = perf.correlation_matrix(frame, min_obs=min_obs)
        except InsufficientHistoryError as err:
            raise InsufficientDataError(str(err), code="INSUFFICIENT_HISTORY") from err
        complete = frame.dropna()
        return CorrelationReport(
            portfolio_id=portfolio.id,
            price_source=provider.name,
            symbols=[instruments[i].symbol for i in usable],
            start=pd.Timestamp(complete.index[0]).date(),
            end=pd.Timestamp(complete.index[-1]).date(),
            observations=len(complete),
            correlation=corr.to_numpy().round(10).tolist(),
            covariance=cov.to_numpy().round(12).tolist(),
            volatility=[math.sqrt(float(cov.loc[i, i])) for i in usable],
            excluded=excluded,
            notes=[
                "Daily total-return prices (adjusted close); only dates on which every listed "
                "holding traded are used.",
                f"Covariance and volatility are annualised with P = {periods}.",
                "Correlations estimated from one year of data are noisy and rise in crises, "
                "exactly when diversification is needed most.",
            ],
        )


def _money(value: Decimal | None) -> Decimal | None:
    return value.quantize(MONEY_STEP) if value is not None else None

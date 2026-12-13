"""Portfolio optimisation for one portfolio: suggested weights, and whether the method worked.

Pipeline:

    holdings (valued as in Risk) + chosen extra stocks
        -> daily returns on the days every stock has a price
        -> shrunk expected returns and covariance (last `window_days`)
        -> equal weight / minimum variance / risk parity / maximum Sharpe, and the frontier
        -> walk-forward test of the same methods on the history before today

Nothing here trades. The result is a comparison of weightings, stored with its inputs.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, DomainValidationError, InsufficientDataError, NotFoundError
from app.core.logging import request_id_ctx
from app.engines.market_data.calendar import expected_latest_trading_day
from app.engines.optimization import backtest as bt
from app.engines.optimization import estimates as est
from app.engines.optimization import optimizer as opt
from app.models import AuditLog, Instrument, OptimizationResult, User
from app.models.enums import OptimizationMethod, RunStatus
from app.providers.registry import ProviderRegistry
from app.repositories import analytics_repository as analytics_repo
from app.repositories import ml_repository as universe_repo
from app.repositories import optimization_repository as repo
from app.repositories import portfolio_repository
from app.schemas.optimization import (
    AssetOut,
    BacktestOut,
    CandidateOut,
    FrontierPoint,
    HeldOut,
    OptimizationReport,
    OptimizationRequest,
    OptimizationRunSummary,
    PortfolioOut,
    PositionOut,
    StrategyOut,
    UniverseOut,
)
from app.services.risk_service import Book, RiskService

PAISE = Decimal("0.01")
MIN_OBSERVATIONS = 126  # half a year of returns for every stock
REBALANCE_DAYS = 63
MIN_TEST_BLOCKS = 2
CURVE_STEP = 5
FIRST_DAY = date(1990, 1, 1)
CURRENT = "CURRENT"
BENCHMARK = "BENCHMARK"

LABELS: dict[OptimizationMethod, tuple[str, str]] = {
    OptimizationMethod.EQUAL_WEIGHT: (
        "Equal weight",
        "The same amount in every stock. Needs no estimates, so it cannot be fooled by them: "
        "the rule the others have to beat.",
    ),
    OptimizationMethod.MIN_VARIANCE: (
        "Minimum variance",
        "The lowest estimated volatility. Uses the covariance only, no return estimates.",
    ),
    OptimizationMethod.RISK_PARITY: (
        "Risk parity",
        "Every stock contributes the same share of the risk. Uses the covariance only.",
    ),
    OptimizationMethod.MAX_SHARPE: (
        "Maximum Sharpe",
        "The highest estimated return per unit of risk. Uses return estimates, the least "
        "reliable input.",
    ),
}

ASSUMPTIONS = [
    "Long-only and fully invested: weights are shares of the invested part and add up to 100%. "
    "Cash is left as it is.",
    "Expected returns are past averages pulled towards the group's average (James-Stein, "
    "Jorion 1986). The covariance is shrunk with Ledoit-Wolf.",
    "Returns are daily total returns (adjusted closes) on the days every stock has a price.",
    "Turnover is one-way: selling 10% and buying 10% of something else is 10%. Costs are charged "
    "on both sides.",
    "Equal weight and risk parity are replaced by the closest allowed portfolio (least tracking "
    "error) when the limits rule the exact one out.",
]
LIMITATIONS = [
    "Expected returns are barely measurable: compare each estimate with its own error. Treat the "
    "maximum-Sharpe weights as the most fragile result.",
    "The stock list was chosen today, knowing which companies did well. That flatters every "
    "strategy in the test, and today's weights most of all.",
    "NIFTY 50 here is the price index, without dividends (roughly 1 to 1.5% a year), and pays no "
    "trading costs. The strategies include dividends and costs.",
    "Taxes on realised gains, whole-share rounding and market impact are ignored.",
    "A comparison of methods for learning, not advice to buy or sell anything.",
]


def _money(value: Decimal, fraction: float) -> Decimal:
    return (value * Decimal(repr(float(fraction)))).quantize(PAISE)


def _ratio(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(repr(round(float(value), 10)))


@dataclass
class Inputs:
    instruments: list[Instrument]  # holdings first (largest first), then the picks
    current: np.ndarray  # weights of the invested part, 0 for picks
    returns: pd.DataFrame  # days x stocks, no gaps, all usable history
    benchmark: np.ndarray | None  # on the same days
    warnings: list[str]


class OptimizationService:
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
        self.user = user
        self.now = now
        self.risk = RiskService(session, settings, registry, user, now=now)

    # ------------------------------------------------------------------ inputs
    def universe(self, portfolio_id: uuid.UUID, price_source: str | None = None) -> UniverseOut:
        book = self.risk.book(portfolio_id, price_source)
        held = {universe_repo.company_key(p.instrument) for p in book.positions}
        included, _ = universe_repo.equity_universe(self.session, book.source)
        return UniverseOut(
            as_of=book.as_of,
            invested_value=book.invested.quantize(PAISE),
            cash=book.cash.quantize(PAISE),
            holdings=[
                HeldOut(
                    symbol=p.instrument.symbol,
                    name=p.instrument.name,
                    sector=p.instrument.sector,
                    weight=float(p.market_value / book.invested),
                    market_value=p.market_value.quantize(PAISE),
                )
                for p in book.positions
            ],
            candidates=[
                CandidateOut(symbol=i.symbol, name=i.name, sector=i.sector)
                for i in included
                if universe_repo.company_key(i) not in held
            ],
        )

    def _picks(self, symbols: list[str], book: Book) -> list[Instrument]:
        wanted = list(dict.fromkeys(s.strip().upper() for s in symbols))
        found = repo.instruments_by_symbol(self.session, wanted)
        unknown = [s for s in wanted if s not in found]
        if unknown:
            raise DomainValidationError(
                f"Unknown stock(s): {', '.join(unknown)}", code="UNKNOWN_SYMBOL"
            )
        companies = {
            universe_repo.company_key(p.instrument): p.instrument.symbol for p in book.positions
        }
        picks = []
        for symbol in wanted:
            instrument = found[symbol]
            key = universe_repo.company_key(instrument)
            if companies.get(key) == instrument.symbol:
                continue  # already held: nothing to add
            if key in companies:
                raise DomainValidationError(
                    f"{instrument.symbol} is the same company as {companies[key]}",
                    code="DUPLICATE_COMPANY",
                )
            companies[key] = instrument.symbol
            picks.append(instrument)
        return picks

    def _inputs(self, book: Book, request: OptimizationRequest) -> Inputs:
        warnings = list(book.warnings)
        instruments = [p.instrument for p in book.positions] + self._picks(request.symbols, book)
        if len(instruments) < 2:
            raise InsufficientDataError(
                "Optimising needs at least two stocks: add some from the list.",
                code="TOO_FEW_STOCKS",
            )
        invested = float(book.invested)
        held = {p.instrument.id: float(p.market_value) / invested for p in book.positions}
        current = np.array([held.get(i.id, 0.0) for i in instruments])

        # Today's bar is a mid-session price until the evening: never estimate from it.
        last = min(
            book.as_of,
            expected_latest_trading_day(self.now(), self.settings.market_data_available_after_ist),
        )
        ids = [i.id for i in instruments]
        columns = ids + ([book.benchmark_id] if book.benchmark_id else [])
        prices = analytics_repo.return_prices(
            self.session, columns, book.source, FIRST_DAY, last
        ).reindex(columns=columns)
        stocks = prices[ids]
        short = {
            i.symbol: int(stocks[i.id].notna().sum())
            for i in instruments
            if stocks[i.id].notna().sum() <= MIN_OBSERVATIONS
        }
        if short:
            listed = ", ".join(f"{s} ({n} days)" for s, n in short.items())
            raise InsufficientDataError(
                f"Every stock needs more than {MIN_OBSERVATIONS} days of {book.source} prices. "
                f"Too short: {listed}. Sync them under Market data, or leave them out if they "
                "are not holdings.",
                code="INSUFFICIENT_HISTORY",
                details={"short": short, "required": MIN_OBSERVATIONS},
            )
        common = stocks.dropna()
        if len(common) <= MIN_OBSERVATIONS:
            raise InsufficientDataError(
                f"Only {len(common)} days on which every stock has a price (need more than "
                f"{MIN_OBSERVATIONS}).",
                code="INSUFFICIENT_HISTORY",
            )

        bench: pd.Series | None = None
        if book.benchmark_id is not None:
            series = prices[book.benchmark_id].reindex(common.index)
            if series.notna().mean() >= 0.98:
                common = common[series.notna()]
                bench = series.dropna().pct_change().iloc[1:]
        if bench is None:
            warnings.append("No benchmark history for these days: the test omits the benchmark.")

        skipped = int((stocks.loc[common.index[0] : common.index[-1]].shape[0]) - len(common))
        if skipped:
            warnings.append(
                f"On {skipped} day(s) at least one stock had no price. The move across the gap is "
                "counted in one step, not filled in."
            )
        starts = {i.symbol: stocks[i.id].first_valid_index() for i in instruments}
        latest = max(starts, key=lambda s: starts[s])
        if (starts[latest] - min(starts.values())).days > 90:
            warnings.append(
                f"{latest} has prices only from {starts[latest].date()}, which shortens the "
                "history for every stock."
            )
        return Inputs(
            instruments=instruments,
            current=current,
            returns=common.pct_change().iloc[1:],
            benchmark=None if bench is None else bench.to_numpy(dtype=float),
            warnings=warnings,
        )

    # ------------------------------------------------------------------ run
    def run(self, portfolio_id: uuid.UUID, request: OptimizationRequest) -> OptimizationReport:
        book = self.risk.book(portfolio_id, request.price_source)
        inputs = self._inputs(book, request)
        periods = self.settings.trading_days_per_year
        rf = (
            self.settings.risk_free_rate_annual
            if request.risk_free_rate is None
            else request.risk_free_rate
        )
        problem = opt.Problem(
            symbols=tuple(i.symbol for i in inputs.instruments),
            sectors=opt.sector_list([i.sector for i in inputs.instruments]),
            current=inputs.current,
            limits=opt.Limits(
                max_weight=request.max_weight,
                min_weight=request.min_weight,
                max_sector=request.max_sector,
                max_turnover=request.max_turnover,
            ),
        )
        window = inputs.returns.iloc[-request.window_days :]
        warnings = inputs.warnings
        if len(window) < request.window_days:
            warnings.append(
                f"Only {len(window)} days of common history: shorter than the "
                f"{request.window_days} days asked for."
            )
        try:
            opt.check_feasible(problem)
            estimate = est.estimate(window.to_numpy(dtype=float), periods)
            portfolios, weights = self._portfolios(problem, estimate, rf, book, request)
            frontier = opt.efficient_frontier(problem, estimate.covariance, estimate.expected)
            backtest = self._backtest(problem, inputs, rf, request, periods)
        except opt.InfeasibleError as exc:
            raise DomainValidationError(f"{exc}.", code="INFEASIBLE_LIMITS") from exc
        except opt.SolverError as exc:
            raise AppError(f"{exc}. Try slightly looser limits.", code="OPTIMIZER_FAILED") from exc

        report = OptimizationReport(
            portfolio_id=book.portfolio.id,
            run_group=uuid.uuid4(),
            created_at=self.now(),
            price_source=book.source,
            prices_synthetic=book.synthetic,
            as_of=book.as_of,
            invested_value=book.invested.quantize(PAISE),
            cash=book.cash.quantize(PAISE),
            request=request,
            risk_free_rate=rf,
            data_start=pd.Timestamp(window.index[0]).date(),
            data_end=pd.Timestamp(window.index[-1]).date(),
            observations=len(window),
            mean_shrinkage=estimate.mean_shrinkage,
            covariance_shrinkage=estimate.covariance_shrinkage,
            assets=[
                AssetOut(
                    symbol=i.symbol,
                    name=i.name,
                    sector=i.sector,
                    held=bool(inputs.current[k] > 0),
                    current_weight=float(inputs.current[k]),
                    expected_return=float(estimate.expected[k]),
                    sample_return=float(estimate.sample_mean[k]),
                    return_error=float(estimate.standard_error[k]),
                    volatility=float(estimate.volatility[k]),
                )
                for k, i in enumerate(inputs.instruments)
            ],
            current=_portfolio(
                CURRENT,
                "Today's weights",
                "What the portfolio holds now.",
                inputs.current,
                problem,
                estimate,
                rf,
                book,
                request,
            ),
            portfolios=portfolios,
            frontier=[
                FrontierPoint(
                    volatility=opt.volatility(w, estimate.covariance),
                    expected_return=float(estimate.expected @ w),
                )
                for w in frontier
            ],
            backtest=backtest,
            warnings=warnings,
            assumptions=ASSUMPTIONS,
            limitations=LIMITATIONS,
        )
        self._store(report, weights)
        return report

    def _rules(self, rf: float) -> dict[OptimizationMethod, bt.Rule]:
        return {
            OptimizationMethod.EQUAL_WEIGHT: lambda p, e: opt.equal_weight(p, e.covariance),
            OptimizationMethod.MIN_VARIANCE: lambda p, e: opt.min_variance(p, e.covariance),
            OptimizationMethod.RISK_PARITY: lambda p, e: opt.risk_parity(p, e.covariance),
            OptimizationMethod.MAX_SHARPE: lambda p, e: opt.max_sharpe(
                p, e.covariance, e.expected, rf
            ),
        }

    def _portfolios(
        self,
        problem: opt.Problem,
        estimate: est.Estimates,
        rf: float,
        book: Book,
        request: OptimizationRequest,
    ) -> tuple[list[PortfolioOut], dict[OptimizationMethod, np.ndarray]]:
        textbook = {
            OptimizationMethod.EQUAL_WEIGHT: np.full(problem.n, 1 / problem.n),
            OptimizationMethod.RISK_PARITY: opt.equal_risk_weights(estimate.covariance),
        }
        out, weights = [], {}
        for method, rule in self._rules(rf).items():
            label, description = LABELS[method]
            try:
                w = rule(problem, estimate)
            except opt.NoExcessReturnError as exc:
                out.append(
                    PortfolioOut(
                        method=method.value,
                        label=label,
                        description=description,
                        available=False,
                        reason=f"{exc}.",
                    )
                )
                continue
            weights[method] = w
            portfolio = _portfolio(
                method.value, label, description, w, problem, estimate, rf, book, request
            )
            exact = textbook.get(method)
            portfolio.adjusted = exact is not None and not np.allclose(w, exact, atol=1e-3)
            out.append(portfolio)
        return out, weights

    def _backtest(
        self,
        problem: opt.Problem,
        inputs: Inputs,
        rf: float,
        request: OptimizationRequest,
        periods: int,
    ) -> BacktestOut:
        days = len(inputs.returns)
        needed = request.window_days + MIN_TEST_BLOCKS * REBALANCE_DAYS
        if days < needed:
            return BacktestOut(
                available=False,
                reason=f"The test needs {needed} days on which every stock has a price "
                f"({request.window_days} to learn from and at least "
                f"{MIN_TEST_BLOCKS * REBALANCE_DAYS} to test on); there are {days}. A shorter "
                "learning window or leaving out the stock with the shortest history helps.",
            )
        rules: dict[str, bt.Rule] = {m.value: r for m, r in self._rules(rf).items()}
        rules[CURRENT] = lambda p, e: inputs.current
        results = bt.run(
            inputs.returns.to_numpy(dtype=float),
            problem,
            rules,
            window_days=request.window_days,
            rebalance_days=REBALANCE_DAYS,
            cost_rate=request.cost_rate,
            periods_per_year=periods,
        )
        dates = [pd.Timestamp(d).date() for d in inputs.returns.index[request.window_days :]]
        keep = sorted({*range(0, len(dates), CURVE_STEP), len(dates) - 1})
        series = {name: r.returns for name, r in results.items()}
        if inputs.benchmark is not None:
            series[BENCHMARK] = inputs.benchmark[request.window_days :]
        strategies = []
        for name, daily in series.items():
            p = bt.performance(daily, rf, periods)
            result = results.get(name)
            strategies.append(
                StrategyOut(
                    method=name,
                    label=_label(name),
                    annual_return=p.annual_return,
                    volatility=p.volatility,
                    sharpe=p.sharpe,
                    sharpe_error=p.sharpe_error,
                    max_drawdown=p.max_drawdown,
                    average_turnover=float(np.mean(result.turnovers)) if result else None,
                    total_cost=result.costs if result else None,
                    promised_return=float(np.mean(result.promised_return)) if result else None,
                    promised_volatility=float(np.mean(result.promised_volatility))
                    if result
                    else None,
                    relaxed_turnover=result.relaxed_turnover if result else 0,
                    fallbacks=result.fallbacks if result else 0,
                )
            )
        return BacktestOut(
            available=True,
            start=dates[0],
            end=dates[-1],
            days=len(dates),
            rebalances=len(bt.rebalance_starts(days, request.window_days, REBALANCE_DAYS)),
            rebalance_days=REBALANCE_DAYS,
            strategies=strategies,
            curve_dates=[dates[k] for k in keep],
            curves={
                name: [round(float(v), 6) for v in np.cumprod(1 + daily)[keep]]
                for name, daily in series.items()
            },
        )

    # ------------------------------------------------------------------ storage
    def _store(
        self, report: OptimizationReport, weights: dict[OptimizationMethod, np.ndarray]
    ) -> None:
        request = report.request.model_dump(mode="json")
        limits = ("max_weight", "min_weight", "max_sector", "max_turnover")
        symbols = [a.symbol for a in report.assets]
        by_method = {p.method: p for p in report.portfolios}
        rows = []
        for method, w in weights.items():
            p = by_method[method.value]
            rows.append(
                OptimizationResult(
                    portfolio_id=report.portfolio_id,
                    run_group=report.run_group,
                    method=method,
                    constraints={k: request[k] for k in limits},
                    inputs={
                        "symbols": symbols,
                        "window_days": request["window_days"],
                        "observations": report.observations,
                        "risk_free_rate": report.risk_free_rate,
                        "cost_rate": request["cost_rate"],
                        "price_source": report.price_source,
                        "mean_shrinkage": report.mean_shrinkage,
                        "covariance_shrinkage": report.covariance_shrinkage,
                    },
                    weights={s: float(v) for s, v in zip(symbols, w, strict=True)},
                    expected_return=_ratio(p.expected_return),
                    expected_volatility=_ratio(p.volatility),
                    sharpe_ratio=_ratio(p.sharpe),
                    data_start=report.data_start,
                    data_end=report.data_end,
                    status=RunStatus.COMPLETED,
                    created_by_id=self.user.id,
                    created_at=report.created_at,
                    report=report.model_dump(mode="json")
                    if method is OptimizationMethod.EQUAL_WEIGHT
                    else None,
                )
            )
        repo.add_run(self.session, rows)
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action="optimization.run",
                entity_type="portfolio",
                entity_id=str(report.portfolio_id),
                details={"run_group": str(report.run_group), "symbols": symbols, **request},
                request_id=request_id_ctx.get(),
            )
        )
        self.session.commit()

    def _owned(self, portfolio_id: uuid.UUID) -> uuid.UUID:
        portfolio = portfolio_repository.get_owned_portfolio(
            self.session, portfolio_id, self.user.id
        )
        if portfolio is None:
            raise NotFoundError("Portfolio not found", code="PORTFOLIO_NOT_FOUND")
        return portfolio.id

    def latest(self, portfolio_id: uuid.UUID) -> OptimizationReport:
        rows = repo.reports(self.session, self._owned(portfolio_id), 1)
        if not rows:
            raise NotFoundError("No optimisation for this portfolio yet", code="NO_OPTIMIZATION")
        return OptimizationReport.model_validate(rows[0].report)

    def stored(self, portfolio_id: uuid.UUID, run_group: uuid.UUID) -> OptimizationReport:
        row = repo.report(self.session, self._owned(portfolio_id), run_group)
        if row is None:
            raise NotFoundError("Optimisation run not found", code="RUN_NOT_FOUND")
        return OptimizationReport.model_validate(row.report)

    def runs(self, portfolio_id: uuid.UUID, limit: int = 20) -> list[OptimizationRunSummary]:
        out = []
        for row in repo.reports(self.session, self._owned(portfolio_id), limit):
            report = OptimizationReport.model_validate(row.report)
            lowest = next(
                p for p in report.portfolios if p.method == OptimizationMethod.MIN_VARIANCE
            )
            out.append(
                OptimizationRunSummary(
                    run_group=report.run_group,
                    created_at=report.created_at,
                    stocks=len(report.assets),
                    headline=f"{len(report.assets)} stocks: volatility "
                    f"{(report.current.volatility or 0) * 100:.1f}% today, "
                    f"{(lowest.volatility or 0) * 100:.1f}% at minimum variance",
                )
            )
        return out


def _label(name: str) -> str:
    if name == CURRENT:
        return "Today's weights"
    if name == BENCHMARK:
        return "NIFTY 50 (price index)"
    return LABELS[OptimizationMethod(name)][0]


def _portfolio(
    method: str,
    label: str,
    description: str,
    weights: np.ndarray,
    problem: opt.Problem,
    estimate: est.Estimates,
    rf: float,
    book: Book,
    request: OptimizationRequest,
) -> PortfolioOut:
    assert problem.current is not None
    change = weights - problem.current
    vol = opt.volatility(weights, estimate.covariance)
    expected = float(estimate.expected @ weights)
    shares = opt.risk_shares(weights, estimate.covariance)
    traded = float(np.abs(change).sum())
    return PortfolioOut(
        method=method,
        label=label,
        description=description,
        expected_return=expected,
        volatility=vol,
        sharpe=(expected - rf) / vol,
        effective_holdings=float(1 / (weights**2).sum()),
        turnover=traded / 2,
        traded_amount=_money(book.invested, traded),
        cost_amount=_money(book.invested, traded * request.cost_rate),
        positions=[
            PositionOut(
                symbol=symbol,
                weight=float(weights[k]),
                change=float(change[k]),
                trade_amount=_money(book.invested, change[k]),
                risk_share=float(shares[k]),
            )
            for k, symbol in enumerate(problem.symbols)
        ],
    )

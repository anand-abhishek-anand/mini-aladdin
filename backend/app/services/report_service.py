"""Portfolio reports, the ledger download and the dashboard.

Nothing is calculated here that another service does not already calculate. Holdings and performance
are worked out now; risk, stress and optimisation come from the newest *saved* run, with its date
and settings. A section without a run says so, and a run older than the last change to the ledger
is marked, because it describes a portfolio that no longer exists.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.logging import request_id_ctx
from app.engines.market_data.calendar import IST
from app.models import AuditLog, Portfolio, Transaction, User
from app.models.enums import RiskAnalysisType
from app.providers.registry import ProviderRegistry
from app.reports import csv_files, excel, pdf
from app.reports.content import Cell, Chart, Column, Line, Report, Section, Table
from app.repositories import portfolio_repository as portfolio_repo
from app.repositories import risk_repository as risk_repo
from app.schemas.analytics import PerformanceReport
from app.schemas.optimization import OptimizationReport
from app.schemas.portfolio import PortfolioSummary
from app.schemas.report import (
    Dashboard,
    DashboardPortfolio,
    DashboardTotals,
    DashboardVaR,
    ReportContents,
    ReportFormat,
    ReportSection,
)
from app.schemas.risk import RiskReport, StressReport
from app.services.analytics_service import AnalyticsService
from app.services.optimization_service import OptimizationService
from app.services.portfolio_service import PortfolioService
from app.services.risk_service import RiskService

DISCLAIMER = (
    "Educational prototype. Not investment, tax or legal advice. Prices come from unofficial, "
    "delayed sources and may be wrong. Past results do not predict future results."
)
OUTDATED = (
    "Made before the latest change to your transactions, so it describes an earlier portfolio. "
    "Run it again for current figures."
)
STALE_DAYS = 5  # calendar days: a long weekend is normal, a week without prices is not
TREND_POINTS = 60
MEDIA = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "application/zip",
}
METHODS = {
    "historical": "Historical",
    "parametric": "Parametric",
    "monte_carlo": "Monte Carlo",
}


class ReportService:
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
        self.user = user
        self.now = now
        self.portfolios = PortfolioService(session, settings, registry, user, now=now)
        self.analytics = AnalyticsService(session, settings, registry, user, now=now)
        self.risk = RiskService(session, settings, registry, user, now=now)
        self.optimization = OptimizationService(session, settings, registry, user, now=now)

    # --- saved runs ---------------------------------------------------------------------------

    def _var(self, portfolio_id: uuid.UUID) -> RiskReport | None:
        try:
            return self.risk.latest(portfolio_id)
        except NotFoundError as exc:
            if exc.code != "NO_RISK_RUN":
                raise
            return None

    def _stress(self, portfolio_id: uuid.UUID) -> StressReport | None:
        row = risk_repo.latest_of_type(self.session, portfolio_id, RiskAnalysisType.STRESS_TEST)
        return StressReport.model_validate(row.result) if row else None

    def _optimised(self, portfolio_id: uuid.UUID) -> OptimizationReport | None:
        try:
            return self.optimization.latest(portfolio_id)
        except NotFoundError as exc:
            if exc.code != "NO_OPTIMIZATION":
                raise
            return None

    def _ledger_changed(self, portfolio_id: uuid.UUID) -> datetime | None:
        return self.session.scalar(
            select(func.max(Transaction.created_at)).where(Transaction.portfolio_id == portfolio_id)
        )

    # --- contents -----------------------------------------------------------------------------

    def contents(self, portfolio_id: uuid.UUID) -> ReportContents:
        """What a download would contain, before downloading it."""
        portfolio = self.portfolios.get(portfolio_id)
        changed = self._ledger_changed(portfolio.id)
        base = f"/portfolios/{portfolio.id}"
        transactions = portfolio_repo.transaction_count(self.session, portfolio.id)
        current = "Calculated when you download" if transactions else "No transactions yet"

        def saved(
            key: str, title: str, run: RiskReport | StressReport | OptimizationReport | None
        ) -> ReportSection:
            page = "optimization" if key == "optimization" else "risk"
            return ReportSection(
                key=key,
                title=title,
                included=run is not None,
                detail="Saved run" if run else "No run yet",
                created_at=run.created_at if run else None,
                outdated=bool(run and changed and run.created_at < changed),
                link=f"{base}/{page}",
            )

        def live(key: str, title: str, link: str) -> ReportSection:
            return ReportSection(
                key=key, title=title, included=transactions > 0, detail=current, link=link
            )

        return ReportContents(
            portfolio_id=portfolio.id,
            portfolio_name=portfolio.name,
            sections=[
                live("holdings", "Holdings and profit", base),
                live("performance", "Performance", f"{base}/performance"),
                saved("var", "Value at Risk", self._var(portfolio.id)),
                saved("stress", "Stress test", self._stress(portfolio.id)),
                saved("optimization", "Optimisation", self._optimised(portfolio.id)),
                live("transactions", "Transactions (Excel and CSV only)", base),
            ],
        )

    # --- download -----------------------------------------------------------------------------

    def download(self, portfolio_id: uuid.UUID, fmt: ReportFormat) -> tuple[str, str, bytes]:
        """(file name, media type, content)"""
        portfolio = self.portfolios.get(portfolio_id)
        report = self.build(portfolio)
        body = {"pdf": pdf.render, "xlsx": excel.render, "csv": csv_files.render}[fmt](report)
        extension = "zip" if fmt == "csv" else fmt
        self._audit("report.download", portfolio.id, fmt)
        return f"{self._name(portfolio, 'report')}.{extension}", MEDIA[fmt], body

    def ledger(self, portfolio_id: uuid.UUID) -> tuple[str, str, bytes]:
        portfolio = self.portfolios.get(portfolio_id)
        body = csv_files.table_csv(self._transactions(portfolio.id))
        self._audit("ledger.download", portfolio.id, "csv")
        return f"{self._name(portfolio, 'transactions')}.csv", "text/csv; charset=utf-8", body

    def _name(self, portfolio: Portfolio, what: str) -> str:
        """Letters, digits and dashes only: this goes into an HTTP header and a file system."""
        plain = unicodedata.normalize("NFKD", portfolio.name).encode("ascii", "ignore").decode()
        slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:40] or "portfolio"
        return f"{slug}-{what}-{self.now().astimezone(IST):%Y%m%d-%H%M}"

    def _audit(self, action: str, portfolio_id: uuid.UUID, fmt: str) -> None:
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action=action,
                entity_type="portfolio",
                entity_id=str(portfolio_id),
                details={"format": fmt},
                request_id=request_id_ctx.get(),
            )
        )
        self.session.commit()

    def build(self, portfolio: Portfolio) -> Report:
        summary = self.portfolios.summary(portfolio.id)
        changed = self._ledger_changed(portfolio.id)
        sections = [
            _holdings(summary),
            self._performance(portfolio.id),
            _var_section(self._var(portfolio.id), changed),
            _stress_section(self._stress(portfolio.id), changed),
            _optimization_section(self._optimised(portfolio.id), changed),
            Section(
                "transactions",
                "Transactions",
                "The full ledger is in the Excel and CSV versions of this report.",
                tables=[self._transactions(portfolio.id)],
            ),
        ]
        warnings = []
        if summary.prices_synthetic:
            warnings.append("Prices are SYNTHETIC demo data: the figures illustrate the method.")
        prices = summary.price_source
        if summary.oldest_price_date:
            prices += f", last close {summary.oldest_price_date:%d %b %Y} or later"
        return Report(
            title=f"{portfolio.name}: portfolio report",
            generated_at=self.now().astimezone(IST),
            facts=[
                ("Benchmark", portfolio.benchmark.name if portfolio.benchmark else "none"),
                ("Prices", prices),
                ("Currency", "Indian rupees (₹)"),
            ],
            sections=sections,
            warnings=warnings,
            disclaimer=DISCLAIMER,
        )

    def _performance(self, portfolio_id: uuid.UUID) -> Section:
        try:
            report = self.analytics.performance(portfolio_id)
        except AppError as exc:
            return Section("performance", "Performance", f"Not available: {exc.message}")
        return _performance_section(report)

    def _transactions(self, portfolio_id: uuid.UUID) -> Table:
        total = portfolio_repo.transaction_count(self.session, portfolio_id)
        rows, _ = portfolio_repo.list_transactions(
            self.session, portfolio_id, limit=max(total, 1), offset=0
        )
        return Table(
            "Transactions",
            [
                Column("Trade date", "date"),
                Column("Type"),
                Column("Symbol"),
                Column("Name"),
                Column("Quantity", "number"),
                Column("Price", "money"),
                Column("Gross amount", "money"),
                Column("Fees", "money"),
                Column("Taxes", "money"),
                Column("Cash effect", "money"),
                Column("Split ratio", "number"),
                Column("Status"),
                Column("Notes"),
                Column("Entry number", "integer"),
                Column("Transaction id"),
                Column("Reverses id"),
            ],
            [
                [
                    t.trade_date,
                    t.txn_type.value,
                    t.instrument.symbol if t.instrument else None,
                    t.instrument.name if t.instrument else None,
                    t.quantity,
                    t.price,
                    t.gross_amount,
                    t.fees,
                    t.taxes,
                    t.net_cash_amount,
                    t.split_ratio,
                    t.status.value,
                    t.notes,
                    t.sequence,
                    str(t.id),
                    str(t.reverses_transaction_id) if t.reverses_transaction_id else None,
                ]
                for t in reversed(rows)  # oldest first, as a ledger is read
            ],
            data_only=True,
        )

    # --- dashboard ----------------------------------------------------------------------------

    def dashboard(self) -> Dashboard:
        cards = [self._card(p, count) for p, count in self.portfolios.list_owned()]
        used = [c for c in cards if c.transactions]
        unvalued = [c.name for c in used if c.total_value is None]

        def total(values: list[Decimal | None]) -> Decimal | None:
            known = [v for v in values if v is not None]
            # A total that leaves one portfolio out would look like a loss.
            return sum(known, Decimal("0.00")) if len(known) == len(values) else None

        return Dashboard(
            totals=DashboardTotals(
                total_value=total([c.total_value for c in used]),
                cash=sum((c.cash for c in used), Decimal("0.00")),
                net_contributions=sum((c.net_contributions for c in used), Decimal("0.00")),
                total_pnl=total([c.total_pnl for c in used]),
                unvalued=unvalued,
            ),
            portfolios=cards,
        )

    def _card(self, portfolio: Portfolio, transactions: int) -> DashboardPortfolio:
        summary = self.portfolios.summary(portfolio.id)
        warnings: list[str] = []
        if summary.prices_synthetic and transactions:
            warnings.append("Synthetic demo prices")
        if summary.missing_prices:
            warnings.append(f"No price for {', '.join(summary.missing_prices)}")
        today = self.now().astimezone(IST).date()
        if summary.oldest_price_date and (today - summary.oldest_price_date).days > STALE_DAYS:
            warnings.append(f"Prices are old: {summary.oldest_price_date:%d %b %Y}")
        card = DashboardPortfolio(
            id=portfolio.id,
            name=portfolio.name,
            transactions=transactions,
            holdings=len(summary.holdings),
            total_value=summary.total_value,
            cash=summary.cash,
            net_contributions=summary.net_contributions,
            total_pnl=summary.total_pnl,
            price_date=summary.oldest_price_date,
            benchmark_name=portfolio.benchmark.name if portfolio.benchmark else None,
            warnings=warnings,
        )
        if not transactions:
            return card
        try:
            performance = self.analytics.performance(portfolio.id)
        except AppError as exc:
            warnings.append(f"No performance yet: {exc.message}")
        else:
            metrics = {m.key: m.value for m in performance.metrics}
            card.since = performance.start
            card.return_since_start = metrics.get("twr")
            card.benchmark_return = metrics.get("benchmark_return")
            valued = [float(p.total_value) for p in performance.series if p.total_value is not None]
            step = max(1, len(valued) // TREND_POINTS)
            card.trend = valued[::-1][::step][::-1]  # thinned from the end: today's value stays
        run = self._var(portfolio.id)
        if run is not None:
            historical = next((m for m in run.methods if m.method == "historical"), run.methods[0])
            # 95% is the usual level; otherwise the nearest one that was asked for.
            estimate = min(historical.estimates, key=lambda e: abs(e.confidence - 0.95))
            changed = self._ledger_changed(portfolio.id)
            card.var = DashboardVaR(
                amount=estimate.var_amount,
                share=estimate.var,
                confidence=estimate.confidence,
                horizon_days=run.horizon_days,
                created_at=run.created_at,
                outdated=bool(changed and run.created_at < changed),
            )
        return card


# --- sections ---------------------------------------------------------------------------------


def _holdings(s: PortfolioSummary) -> Section:
    facts: list[list[Cell]] = [
        ["Total value", s.total_value],
        ["Cash", s.cash],
        ["Market value of holdings", s.market_value],
        ["Money paid in, net", s.net_contributions],
        ["Total profit", s.total_pnl],
        ["Unrealised profit", s.unrealized_pnl],
        ["Realised profit", s.realized_pnl],
        ["Dividends", s.dividends],
        ["Fees and taxes", s.fees_and_taxes],
    ]
    warnings = []
    if s.missing_prices:
        warnings.append(
            f"No stored price for {', '.join(s.missing_prices)}, so the total value is unknown."
        )
    return Section(
        "holdings",
        "Holdings and profit",
        "Average-cost method. Weights are shares of the invested part, without cash.",
        tables=[
            Table("Summary", [Column("Figure"), Column("Amount", "money")], facts),
            Table(
                "Holdings",
                [
                    Column("Symbol"),
                    Column("Sector"),
                    Column("Quantity", "number"),
                    Column("Average cost", "money"),
                    Column("Last price", "money"),
                    Column("Price date", "date"),
                    Column("Market value", "money"),
                    Column("Weight", "share"),
                    Column("Unrealised profit", "money"),
                    Column("Unrealised %", "share"),
                ],
                [
                    [
                        h.symbol,
                        h.sector,
                        h.quantity,
                        h.average_cost,
                        h.last_price,
                        h.price_date,
                        h.market_value,
                        h.weight,
                        h.unrealized_pnl,
                        h.unrealized_pct,
                    ]
                    for h in s.holdings
                ],
                title="Open positions",
            ),
            Table(
                "Closed positions",
                [
                    Column("Symbol"),
                    Column("Realised profit", "money"),
                    Column("Dividends", "money"),
                ],
                [[h.symbol, h.realized_pnl, h.dividends] for h in s.closed_positions],
                title="Closed positions",
            ),
        ],
        warnings=warnings,
    )


def _performance_section(r: PerformanceReport) -> Section:
    a = r.assumptions
    lines = [Line("Portfolio", [p.cumulative_return for p in r.series])]
    if r.benchmark_name and any(p.benchmark_cumulative_return is not None for p in r.series):
        lines.append(Line(r.benchmark_name, [p.benchmark_cumulative_return for p in r.series]))
    dates = [p.date for p in r.series]

    def metrics(*kinds: str) -> list[list[Cell]]:
        # An empty value needs its reason beside it.
        return [
            [m.label, m.value, m.description if m.value is not None else m.unavailable_reason]
            for m in r.metrics
            if m.kind in kinds
        ]

    return Section(
        "performance",
        "Performance",
        f"From {r.start:%d %b %Y} to {r.end:%d %b %Y}, {r.observations} trading days.",
        charts=[
            Chart("Growth since the start (time-weighted)", dates, lines, "share"),
            Chart(
                "Value and money paid in",
                dates,
                [
                    Line("Total value", [_float(p.total_value) for p in r.series]),
                    Line("Money paid in, net", [_float(p.net_contributions) for p in r.series]),
                ],
                "money",
            ),
        ],
        tables=[
            Table(
                "Returns and risk",
                [Column("Metric"), Column("Value", "share"), Column("What it means")],
                metrics("percent"),
                title="Returns and risk",
            ),
            Table(
                "Ratios",
                [Column("Metric"), Column("Value", "ratio"), Column("What it means")],
                metrics("ratio"),
                title="Ratios",
            ),
            Table(
                "Calendar years",
                [
                    Column("Year"),
                    Column("Portfolio", "share"),
                    Column("Benchmark", "share"),
                    Column("Days", "integer"),
                    Column("Complete"),
                ],
                [
                    [p.period, p.portfolio, p.benchmark, p.observations, _yes(not p.partial)]
                    for p in r.annual_returns
                ],
                title="By calendar year",
            ),
            Table(
                "Monthly returns",
                [
                    Column("Month"),
                    Column("Portfolio", "share"),
                    Column("Benchmark", "share"),
                    Column("Complete"),
                ],
                [
                    [p.period, p.portfolio, p.benchmark, _yes(not p.partial)]
                    for p in r.monthly_returns
                ],
                data_only=True,
            ),
            Table(
                "Daily values",
                [
                    Column("Date", "date"),
                    Column("Total value", "money"),
                    Column("Cash", "money"),
                    Column("Money paid in, net", "money"),
                    Column("Daily return", "share"),
                    Column("Cumulative return", "share"),
                    Column("Benchmark cumulative", "share"),
                    Column("Drawdown", "share"),
                ],
                [
                    [
                        p.date,
                        p.total_value,
                        p.cash,
                        p.net_contributions,
                        p.daily_return,
                        p.cumulative_return,
                        p.benchmark_cumulative_return,
                        p.drawdown,
                    ]
                    for p in r.series
                ],
                data_only=True,
            ),
        ],
        notes=[
            f"Risk-free rate {a.risk_free_rate_annual * 100:.2f}% a year, "
            f"{a.periods_per_year} trading days a year, calendar: {a.calendar}.",
            *a.notes,
        ],
        warnings=r.warnings,
    )


def _missing(key: str, title: str, what: str) -> Section:
    return Section(key, title, f"Not included: you have not run {what} for this portfolio yet.")


def _run_line(run: RiskReport | StressReport | OptimizationReport) -> str:
    made = run.created_at.astimezone(IST)
    return f"Saved run of {made:%d %b %Y, %H:%M} IST, holdings as of {run.as_of:%d %b %Y}."


def _outdated(created: datetime, changed: datetime | None) -> list[str]:
    return [OUTDATED] if changed and created < changed else []


def _var_section(r: RiskReport | None, changed: datetime | None) -> Section:
    if r is None:
        return _missing("var", "Value at Risk", "a Value at Risk calculation")
    d = r.decomposition
    rows: list[list[Cell]] = [
        [METHODS[m.method], e.confidence, e.var_amount, e.var, e.cvar_amount, e.cvar]
        for m in r.methods
        for e in m.estimates
    ]
    notes = [f"{METHODS[m.method]}: {text}" for m in r.methods for text in m.assumptions]
    notes += [f"{METHODS[m.method]}, limitation: {t}" for m in r.methods for t in m.limitations]
    seeds = [m.parameters["seed"] for m in r.methods if m.parameters.get("seed") is not None]
    if seeds:
        notes.append(f"Monte Carlo seed {seeds[0]}: the same seed gives the same figures.")
    days = "1 trading day" if r.horizon_days == 1 else f"{r.horizon_days} trading days"
    return Section(
        "var",
        "Value at Risk",
        f"{_run_line(r)} Horizon {days}; history {r.data_start:%d %b %Y} to "
        f"{r.data_end:%d %b %Y} ({r.observations} days). VaR is a loss that should not be exceeded "
        "at the given confidence. It is not the largest possible loss.",
        tables=[
            Table(
                "Value at Risk",
                [
                    Column("Method"),
                    Column("Confidence", "share"),
                    Column("VaR", "money"),
                    Column("VaR %", "share"),
                    Column("CVaR", "money"),
                    Column("CVaR %", "share"),
                ],
                rows,
            ),
            Table(
                "Risk by holding",
                [
                    Column("Symbol"),
                    Column("Weight incl. cash", "share"),
                    Column("Volatility", "share"),
                    Column("Beta", "ratio"),
                    Column("Share of risk", "share"),
                    Column("Component VaR", "money"),
                ],
                [
                    [
                        x.symbol,
                        x.weight,
                        x.volatility,
                        x.beta,
                        x.risk_share,
                        x.component_var_amount,
                    ]
                    for x in d.assets
                ],
                title="Where the risk comes from",
            ),
        ],
        notes=list(dict.fromkeys([*r.notes, *notes, *d.assumptions, *d.limitations])),
        warnings=[*_outdated(r.created_at, changed), *r.warnings],
    )


def _stress_section(r: StressReport | None, changed: datetime | None) -> Section:
    if r is None:
        return _missing("stress", "Stress test", "a stress test")
    return Section(
        "stress",
        "Stress test",
        f"{_run_line(r)} What each scenario would do to the portfolio. No probability is attached.",
        tables=[
            Table(
                "Stress test",
                [
                    Column("Scenario"),
                    Column("Profit or loss", "money"),
                    Column("Change", "share"),
                    Column("Value after", "money"),
                ],
                [[x.scenario.name, x.pnl, x.pnl_pct, x.total_value_after] for x in r.results],
            ),
            Table(
                "Risk model stress",
                [
                    Column("Scenario"),
                    Column("Confidence", "share"),
                    Column("VaR before", "money"),
                    Column("VaR after", "money"),
                    Column("Change", "share"),
                ],
                [
                    [x.name, x.confidence, x.base_var_amount, x.stressed_var_amount, x.change_pct]
                    for x in r.risk_model_stresses
                ],
                title="If risk itself rises",
            ),
        ],
        notes=[*r.assumptions, *r.limitations],
        warnings=[*_outdated(r.created_at, changed), *r.unavailable, *r.warnings],
    )


def _optimization_section(r: OptimizationReport | None, changed: datetime | None) -> Section:
    if r is None:
        return _missing("optimization", "Optimisation", "an optimisation")
    portfolios = [r.current, *(p for p in r.portfolios if p.available)]
    labels = [p.label for p in portfolios]
    weights = {p.label: {x.symbol: x.weight for x in p.positions} for p in portfolios}
    limits = [f"at most {r.request.max_weight * 100:g}% per stock"]
    if r.request.min_weight:
        limits.append(f"at least {r.request.min_weight * 100:g}% per stock")
    if r.request.max_sector is not None:
        limits.append(f"at most {r.request.max_sector * 100:g}% per sector")
    if r.request.max_turnover is not None:
        limits.append(f"turnover at most {r.request.max_turnover * 100:g}%")
    missing = [f"{p.label}: {p.reason}" for p in r.portfolios if not p.available]
    b = r.backtest
    tested = (
        f"Tested on unseen data from {b.start:%d %b %Y} to {b.end:%d %b %Y}, after costs"
        if b.available and b.start and b.end
        else "Test on unseen data"
    )
    return Section(
        "optimization",
        "Optimisation",
        f"{_run_line(r)} Other ways to weight the same money; limits: {', '.join(limits)}. "
        "Expected returns are estimates with large errors. This is a comparison, not a "
        "recommendation.",
        tables=[
            Table(
                "Weightings",
                [
                    Column("Weighting"),
                    Column("Expected return", "share"),
                    Column("Volatility", "share"),
                    Column("Sharpe", "ratio"),
                    Column("Turnover", "share"),
                    Column("Trading cost", "money"),
                ],
                [
                    [
                        p.label,
                        p.expected_return,
                        p.volatility,
                        p.sharpe,
                        p.turnover,
                        p.cost_amount,
                    ]
                    for p in portfolios
                ],
                title="Estimates",
            ),
            Table(
                "Weights",
                [Column("Symbol"), *(Column(label, "share") for label in labels)],
                [
                    [x.symbol, *(weights[label].get(x.symbol, 0.0) for label in labels)]
                    for x in r.assets
                ],
                title="Weights",
            ),
            Table(
                "Unseen data test",
                [
                    Column("Strategy"),
                    Column("Return a year", "share"),
                    Column("Volatility", "share"),
                    Column("Sharpe", "ratio"),
                    Column("Sharpe error", "ratio"),
                    Column("Worst fall", "share"),
                ],
                [
                    [
                        x.label,
                        x.annual_return,
                        x.volatility,
                        x.sharpe,
                        x.sharpe_error,
                        x.max_drawdown,
                    ]
                    for x in b.strategies
                ],
                title=tested,
            ),
        ],
        notes=[*r.assumptions, *r.limitations],
        warnings=[
            *_outdated(r.created_at, changed),
            *missing,
            *([] if b.available else [f"No test on unseen data: {b.reason}"]),
            *r.warnings,
        ],
    )


def _float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _yes(value: bool) -> str:
    return "yes" if value else "no"

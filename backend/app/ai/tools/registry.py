"""The tools an AI may use. One registry serves both the assistant and the MCP server.

Rules every tool follows:
* It runs as one signed-in user, through the same services as the web app, so ownership is checked
  in the same place. There is no argument with which to name another user.
* It reads and calculates. Nothing here can add, change or delete a transaction, portfolio or file.
* It returns finished, labelled text values ("15.3%", "₹4,71,356"). The model copies numbers; it
  never computes them, and `verify.py` checks that it did not.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, DomainValidationError
from app.models import Portfolio, User
from app.providers.registry import ProviderRegistry
from app.schemas.optimization import OptimizationRequest
from app.schemas.risk import CustomScenario, StressRequest, VaRRequest
from app.services.analytics_service import AnalyticsService
from app.services.document_service import DocumentService
from app.services.ml_service import MLService
from app.services.optimization_service import OptimizationService
from app.services.portfolio_service import PortfolioService
from app.services.risk_service import RiskService, inr

logger = logging.getLogger(__name__)


# --- formatting ------------------------------------------------------------------------------


def pct(value: float | Decimal | None, digits: int = 1) -> str:
    if value is None:
        return "not available"
    text = f"{float(value) * 100:.{digits}f}%"
    return text.removeprefix("-") if float(text[:-1]) == 0 else text


def num(value: float | None, digits: int = 2) -> str:
    return "not available" if value is None else f"{value:.{digits}f}"


def rupees(value: Decimal | None) -> str:
    if value is None:
        return "not available"
    text = inr(abs(value))
    return f"-{text}" if value < 0 and text != "₹0" else text


# --- types -----------------------------------------------------------------------------------


@dataclass
class ToolContext:
    session: Session
    settings: Settings
    providers: ProviderRegistry
    user: User
    portfolio_id: uuid.UUID | None = None  # what "my portfolio" means


@dataclass(frozen=True)
class PassageOut:
    document_id: str
    title: str
    heading: str
    page: int | None
    text: str
    shared: bool


@dataclass
class ToolResult:
    data: dict[str, Any]
    summary: str  # plain sentences with the main numbers: the fallback answer
    ok: bool = True
    # Text from documents. Untrusted: someone else may have written it. Kept apart from `data`
    # so the workflow can keep it away from the model that chooses tools.
    passages: list[PassageOut] = field(default_factory=list)
    link: str | None = None  # where the web app shows this in full


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    args: type[Args]
    run: Callable[[ToolContext, Any], ToolResult]

    @property
    def schema(self) -> dict[str, Any]:
        return simple_schema(self.args.model_json_schema())


def simple_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The JSON Schema subset that every LLM API accepts: no $defs, titles or null unions."""
    if "anyOf" in schema:
        inner = next(s for s in schema["anyOf"] if s.get("type") != "null")
        schema = {**inner, **{k: v for k, v in schema.items() if k != "anyOf"}}
    out: dict[str, Any] = {
        k: schema[k] for k in ("type", "description", "enum", "required") if k in schema
    }
    if "format" in schema and schema["format"] == "date":
        out["description"] = f"{out.get('description', '')} (YYYY-MM-DD)".strip()
    # Ranges go into the text: not every API accepts them as schema keywords.
    words = {
        "minimum": "at least",
        "maximum": "at most",
        "exclusiveMinimum": "more than",
        "exclusiveMaximum": "less than",
    }
    limits = ", ".join(f"{text} {schema[k]:g}" for k, text in words.items() if k in schema)
    if limits:
        out["description"] = f"{out.get('description', '')} ({limits})".strip()
    if "items" in schema:
        out["items"] = simple_schema(schema["items"])
    if out.get("type") == "object":
        out["properties"] = {k: simple_schema(v) for k, v in schema.get("properties", {}).items()}
    return out


# --- portfolio choice ------------------------------------------------------------------------


class PortfolioArgs(Args):
    portfolio: str | None = Field(
        default=None,
        max_length=200,
        description="Portfolio name. Leave out for the user's selected portfolio.",
    )


def _portfolio(ctx: ToolContext, wanted: str | None) -> Portfolio:
    """Only ever looks among the user's own portfolios."""
    owned = [
        p
        for p, _ in PortfolioService(
            ctx.session, ctx.settings, ctx.providers, ctx.user
        ).list_owned()
    ]
    names = ", ".join(f"'{p.name}'" for p in owned) or "none"
    if wanted:
        key = wanted.strip().casefold()
        matches = [p for p in owned if key in (p.name.casefold(), str(p.id))]
        if len(matches) == 1:
            return matches[0]
        problem = "Several portfolios are called" if matches else "There is no portfolio called"
        raise DomainValidationError(
            f"{problem} '{wanted}'. The user's portfolios: {names}", code="UNKNOWN_PORTFOLIO"
        )
    for p in owned:
        if p.id == ctx.portfolio_id:
            return p
    if len(owned) == 1:
        return owned[0]
    raise DomainValidationError(
        f"Say which portfolio. The user's portfolios: {names}", code="PORTFOLIO_NOT_CHOSEN"
    )


def _source_note(source: str, synthetic: bool) -> str:
    return f"{source} (SYNTHETIC demo prices)" if synthetic else source


# --- tools -----------------------------------------------------------------------------------


def _list_portfolios(ctx: ToolContext, _: Args) -> ToolResult:
    service = PortfolioService(ctx.session, ctx.settings, ctx.providers, ctx.user)
    rows = [
        {
            "name": p.name,
            "benchmark": p.benchmark.name if p.benchmark else "none",
            "since": p.inception_date.isoformat() if p.inception_date else "no transactions",
            "transactions": count,
            "selected": p.id == ctx.portfolio_id,
        }
        for p, count in service.list_owned()
    ]
    names = ", ".join(str(r["name"]) for r in rows) or "none yet"
    return ToolResult({"portfolios": rows}, f"Your portfolios: {names}.", link="/portfolios")


def _summary(ctx: ToolContext, args: PortfolioArgs) -> ToolResult:
    p = _portfolio(ctx, args.portfolio)
    s = PortfolioService(ctx.session, ctx.settings, ctx.providers, ctx.user).summary(p.id)
    data = {
        "portfolio": p.name,
        "total_value": rupees(s.total_value),
        "cash": rupees(s.cash),
        "invested_at_market_value": rupees(s.market_value),
        "cost_of_current_holdings": rupees(s.invested_cost),
        "money_put_in_net": rupees(s.net_contributions),
        "unrealised_profit": rupees(s.unrealized_pnl),
        "realised_profit": rupees(s.realized_pnl),
        "dividends": rupees(s.dividends),
        "total_profit": rupees(s.total_pnl),
        "oldest_price_used": s.oldest_price_date.isoformat() if s.oldest_price_date else "none",
        "price_source": _source_note(s.price_source, s.prices_synthetic),
        "missing_prices": s.missing_prices,
        "holdings": [
            {
                "symbol": h.symbol,
                "sector": h.sector or "Unclassified",
                "quantity": f"{h.quantity.normalize():f}",
                "market_value": rupees(h.market_value),
                "share_of_invested": pct(h.weight),
                "unrealised_profit": rupees(h.unrealized_pnl),
                "unrealised_profit_percent": pct(h.unrealized_pct),
            }
            for h in s.holdings
        ],
    }
    if s.total_value is None:
        text = f"{p.name}: no total value, because prices are missing for " + ", ".join(
            s.missing_prices
        )
    else:
        text = (
            f"{p.name} is worth {rupees(s.total_value)}, of which {rupees(s.cash)} is cash. "
            f"Total profit: {rupees(s.total_pnl)}"
        )
    return ToolResult(data, f"{text}.", link=f"/portfolios/{p.id}")


class PerformanceArgs(PortfolioArgs):
    start: date | None = Field(default=None, description="First day; leave out for the beginning")
    end: date | None = Field(default=None, description="Last day; leave out for the latest")


def _performance(ctx: ToolContext, args: PerformanceArgs) -> ToolResult:
    p = _portfolio(ctx, args.portfolio)
    service = AnalyticsService(ctx.session, ctx.settings, ctx.providers, ctx.user)
    r = service.performance(p.id, start=args.start, end=args.end)
    metrics = {
        m.label: (pct(m.value, 2) if m.kind == "percent" else num(m.value))
        if m.value is not None
        else f"not available: {m.unavailable_reason}"
        for m in r.metrics
    }
    data = {
        "portfolio": p.name,
        "from": r.start.isoformat(),
        "to": r.end.isoformat(),
        "trading_days": r.observations,
        "benchmark": r.benchmark_name or "none",
        "gain": rupees(r.investment_gain),
        "metrics": metrics,
        "largest_fall": {
            "depth": pct(r.max_drawdown.depth),
            "peak": r.max_drawdown.peak.isoformat() if r.max_drawdown.peak else "start",
            "bottom": r.max_drawdown.trough.isoformat(),
            "recovered": r.max_drawdown.recovered.isoformat()
            if r.max_drawdown.recovered
            else "not yet",
        }
        if r.max_drawdown
        else "none",
        "profit_by_stock": {c.symbol: rupees(c.pnl) for c in r.contributions[:8]},
        "price_source": _source_note(r.price_source, r.prices_synthetic),
        "warnings": r.warnings,
    }
    shown = "; ".join(f"{m.label}: {metrics[m.label]}" for m in r.metrics[:4])
    text = f"{p.name}, {r.start.isoformat()} to {r.end.isoformat()}. {shown}."
    return ToolResult(data, text, link=f"/portfolios/{p.id}/performance")


class VaRArgs(PortfolioArgs):
    confidence_percent: float = Field(
        default=95, ge=80, le=99.9, description="Confidence level in percent, usually 95 or 99"
    )
    horizon_days: int = Field(default=1, ge=1, le=20, description="Trading days ahead")


def _value_at_risk(ctx: ToolContext, args: VaRArgs) -> ToolResult:
    p = _portfolio(ctx, args.portfolio)
    level = round(args.confidence_percent / 100, 6)
    r = RiskService(ctx.session, ctx.settings, ctx.providers, ctx.user).value_at_risk(
        p.id, VaRRequest(confidence_levels=[level], horizon_days=args.horizon_days)
    )
    methods = {
        m.method: {
            "var": rupees(m.estimates[0].var_amount),
            "var_percent_of_portfolio": pct(m.estimates[0].var, 2),
            "cvar_average_loss_beyond_var": rupees(m.estimates[0].cvar_amount),
            "meaning": m.estimates[0].statement,
        }
        for m in r.methods
    }
    d = r.decomposition
    data = {
        "portfolio": p.name,
        "confidence": f"{args.confidence_percent:g}%",
        "horizon_trading_days": r.horizon_days,
        "total_value": rupees(r.total_value),
        "holdings_as_of": r.as_of.isoformat(),
        "history": {
            "from": r.data_start.isoformat(),
            "to": r.data_end.isoformat(),
            "days": r.observations,
        },
        "methods": methods,
        "annual_volatility": pct(d.volatility),
        "share_of_risk_by_stock": {a.symbol: pct(a.risk_share) for a in d.assets},
        "warnings": r.warnings,
    }
    first = r.methods[0]
    return ToolResult(data, f"{p.name}. {first.estimates[0].statement}", link=_risk(p))


def _risk(p: Portfolio) -> str:
    return f"/portfolios/{p.id}/risk"


class StressArgs(PortfolioArgs):
    market_move_percent: float | None = Field(
        default=None,
        ge=-100,
        le=500,
        description="For example -10 for a 10% market fall. Leave out for the standard scenarios.",
    )


def _stress(ctx: ToolContext, args: StressArgs) -> ToolResult:
    p = _portfolio(ctx, args.portfolio)
    request = StressRequest()
    if args.market_move_percent is not None:
        move = args.market_move_percent
        request = StressRequest(
            custom=[CustomScenario(name=f"Market {move:+g}%", market_shock=round(move / 100, 6))]
        )
    r = RiskService(ctx.session, ctx.settings, ctx.providers, ctx.user).stress(p.id, request)
    rows = [
        {
            "scenario": x.scenario.name,
            "profit_or_loss": rupees(x.pnl),
            "percent_of_portfolio": pct(x.pnl_pct),
            "value_after": rupees(x.total_value_after),
            "worst_hit": {
                line.symbol: rupees(line.pnl) for line in sorted(x.lines, key=lambda i: i.pnl)[:3]
            },
            "notes": x.notes,
        }
        for x in r.results
    ]
    data = {
        "portfolio": p.name,
        "total_value": rupees(r.total_value),
        "holdings_as_of": r.as_of.isoformat(),
        "scenarios": rows,
        "could_not_run": r.unavailable,
        "note": "Each stock's fall is scaled by its beta (how strongly it follows the market).",
    }
    text = "; ".join(
        f"{x['scenario']}: {x['profit_or_loss']} ({x['percent_of_portfolio']})" for x in rows
    )
    return ToolResult(data, f"{p.name}. {text}.", link=_risk(p))


class CompareArgs(PortfolioArgs):
    add_symbols: list[str] = Field(
        default=[], max_length=20, description="Other NSE stocks to consider, e.g. ITC.NS"
    )
    max_weight_percent: float = Field(
        default=100, gt=0, le=100, description="Largest share allowed for one stock"
    )


def _compare(ctx: ToolContext, args: CompareArgs) -> ToolResult:
    p = _portfolio(ctx, args.portfolio)
    r = OptimizationService(ctx.session, ctx.settings, ctx.providers, ctx.user).run(
        p.id,
        OptimizationRequest(
            symbols=[_nse(s) for s in args.add_symbols], max_weight=args.max_weight_percent / 100
        ),
    )
    data = {
        "portfolio": p.name,
        "estimated_from": {
            "from": r.data_start.isoformat(),
            "to": r.data_end.isoformat(),
            "days": r.observations,
        },
        "weightings": {
            x.label: {
                "estimated_volatility": pct(x.volatility),
                "expected_return": pct(x.expected_return),
                "turnover_needed": pct(x.turnover),
                "weights": {i.symbol: pct(i.weight) for i in x.positions if i.weight > 0},
            }
            if x.available
            else f"not available: {x.reason}"
            for x in [r.current, *r.portfolios]
        },
        "walk_forward_test": {
            s.label: {
                "return_a_year": pct(s.annual_return),
                "return_promised": pct(s.promised_return),
                "volatility": pct(s.volatility),
                "sharpe": num(s.sharpe),
                "sharpe_standard_error": num(s.sharpe_error),
            }
            for s in r.backtest.strategies
        }
        or r.backtest.reason,
        "caution": "Expected returns are very uncertain. This compares methods; it is not advice.",
    }
    text = "; ".join(
        f"{x.label}: estimated volatility {pct(x.volatility)}"
        for x in [r.current, *r.portfolios]
        if x.available
    )
    return ToolResult(data, f"{p.name}. {text}.", link=f"/portfolios/{p.id}/optimization")


def _nse(symbol: str) -> str:
    s = symbol.strip().upper()
    return s if "." in s or s.startswith("^") else f"{s}.NS"


class ForecastArgs(Args):
    symbol: str = Field(max_length=30, description="NSE symbol, e.g. RELIANCE.NS")
    task: Literal["volatility", "outperform"] = Field(
        default="volatility",
        description="volatility = next 20 trading days; outperform = beats NIFTY 50 over 5 days",
    )


def _forecast(ctx: ToolContext, args: ForecastArgs) -> ToolResult:
    r = MLService(ctx.session, ctx.settings).local_explanation(args.task, _nse(args.symbol))
    what = (
        "annualised volatility forecast for the next 20 trading days"
        if args.task == "volatility"
        else "probability of beating NIFTY 50 over the next 5 trading days"
    )
    data = {
        "symbol": r.symbol,
        "name": r.name,
        "forecast_is": what,
        "forecast": pct(r.prediction),
        "prices_up_to": r.as_of.isoformat(),
        "model": f"{r.model.algorithm} version {r.model.version}",
        "model_average": pct(r.base_value),
        "effect_of_each_input_family": {g.label: pct(g.effect) for g in r.groups},
        "caution": "Describes the model, not causes. Forecasts can be wrong.",
    }
    return ToolResult(data, f"{r.symbol}: {what}: {pct(r.prediction)}.", link="/predictions")


class SearchArgs(Args):
    query: str = Field(
        min_length=2,
        max_length=300,
        description="Keywords, including synonyms and full forms of abbreviations: "
        "the search matches words, not meanings",
    )


def _search(ctx: ToolContext, args: SearchArgs) -> ToolResult:
    hits = DocumentService(ctx.session, ctx.settings, ctx.user).search(args.query, limit=5)
    passages = [
        PassageOut(
            document_id=str(h.document.id),
            title=h.document.title,
            heading=h.chunk.heading,
            page=h.chunk.page,
            text=h.chunk.text,
            shared=h.document.owner_id is None,
        )
        for h in hits
    ]
    found = f"{len(passages)} passage{'s' if len(passages) != 1 else ''}"
    return ToolResult(
        {"passages_found": len(passages)},
        f"Found {found} in the documents." if passages else "No document mentions this.",
        passages=passages,
        link="/assistant/documents",
    )


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "list_portfolios",
            "List portfolios",
            "The names of the user's portfolios.",
            Args,
            _list_portfolios,
        ),
        Tool(
            "get_portfolio_summary",
            "Portfolio summary",
            "Current value, cash, profit and every holding with its weight.",
            PortfolioArgs,
            _summary,
        ),
        Tool(
            "get_performance",
            "Performance",
            "Returns, volatility, Sharpe, beta, largest fall and the benchmark comparison over a "
            "period.",
            PerformanceArgs,
            _performance,
        ),
        Tool(
            "calculate_value_at_risk",
            "Value at Risk",
            "VaR and CVaR by three methods, plus each stock's share of the risk. The run is saved "
            "in the risk history.",
            VaRArgs,
            _value_at_risk,
        ),
        Tool(
            "run_stress_test",
            "Stress test",
            "Profit or loss if the market moved by a given percentage, or under the standard "
            "scenarios. The run is saved in the risk history.",
            StressArgs,
            _stress,
        ),
        Tool(
            "compare_weightings",
            "Compare weightings",
            "Compares today's weights with equal weight, minimum variance, risk parity and "
            "maximum Sharpe, with a test on unseen data. The run is saved.",
            CompareArgs,
            _compare,
        ),
        Tool(
            "get_forecast",
            "Model forecast",
            "The machine-learning forecast for one NSE stock and what drove it.",
            ForecastArgs,
            _forecast,
        ),
        Tool(
            "search_documents",
            "Search documents",
            "Searches the teaching notes (what VaR, Sharpe, beta and so on mean, and how this app "
            "calculates them) and the user's uploaded files.",
            SearchArgs,
            _search,
        ),
    ]
}


def run_tool(ctx: ToolContext, name: str, arguments: dict[str, Any]) -> ToolResult:
    """Validate and run. Expected problems come back as a result the model can read."""
    tool = TOOLS.get(name)
    if tool is None:
        return _failed(f"There is no tool called '{name[:60]}'")
    try:
        args = tool.args.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()
        )
        return _failed(f"Invalid arguments. {problems}")
    logger.info("tool %s for user %s", name, ctx.user.id)
    try:
        return tool.run(ctx, args)
    except AppError as exc:
        ctx.session.rollback()
        return _failed(exc.message)


def _failed(message: str) -> ToolResult:
    return ToolResult({"error": message}, f"{message.rstrip('.')}.", ok=False)

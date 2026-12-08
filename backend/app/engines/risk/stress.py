"""Stress tests: "what would this portfolio lose if ...?"

A **price scenario** applies an instant percentage move to each holding and revalues it:
`P&L_i = value_i * shock_i`. For plain equity this is exact (no options, no leverage, so value
moves one-for-one with price). Each holding's shock comes from the most specific rule that
matches it:

1. a **symbol** shock ("RELIANCE -25%"), else
2. a **sector** shock ("Information Technology -15%"), else
3. the **market** shock scaled by the holding's beta to NIFTY 50 (a beta-1.4 stock falls 14% when
   the market falls 10%). Without enough history for a beta, beta = 1 is assumed and flagged.

Unlike VaR, a stress test has **no probability attached**. It answers "how bad if this
happens?", not "how likely is it?". The two are complementary.

The rate scenarios use an *illustrative* sector sensitivity table (rate-sensitive sectors such as
banks, real estate and autos fall when rates rise). The figures are rough teaching values, not
estimates; every result built from them says so.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal

PAISE = Decimal("0.01")
MIN_SHOCK = -1.0  # a long equity position cannot lose more than everything
MAX_SHOCK = 5.0

# Illustrative equity response to a +100 bp rise in policy rates, by NSE sector. A rate cut
# applies the opposite sign. Rough, round numbers chosen for teaching; not an estimate.
RATE_SENSITIVITY_PER_100BP: dict[str, float] = {
    "Financial Services": -0.03,
    "Realty": -0.06,
    "Automobile and Auto Components": -0.03,
    "Construction": -0.03,
    "Construction Materials": -0.03,
    "Capital Goods": -0.02,
    "Metals & Mining": -0.02,
    "Power": -0.02,
    "Telecommunication": -0.02,
    "Consumer Durables": -0.02,
    "Oil Gas & Consumable Fuels": -0.01,
    "Fast Moving Consumer Goods": -0.01,
    "Healthcare": 0.0,
    "Information Technology": 0.01,
}
RATE_SENSITIVITY_DEFAULT = -0.02


@dataclass(frozen=True)
class Exposure:
    key: str  # instrument id as a string
    symbol: str
    sector: str | None
    value: Decimal  # market value in rupees
    beta: float | None  # beta to the market index; None when history is too short


@dataclass(frozen=True)
class Scenario:
    key: str
    name: str
    description: str
    market_shock: float | None = None
    sector_shocks: Mapping[str, float] = field(default_factory=dict)
    symbol_shocks: Mapping[str, float] = field(default_factory=dict)
    beta_scaled: bool = True
    illustrative: bool = False

    def __post_init__(self) -> None:
        shocks = [
            *([self.market_shock] if self.market_shock is not None else []),
            *self.sector_shocks.values(),
            *self.symbol_shocks.values(),
        ]
        for shock in shocks:
            if not MIN_SHOCK <= shock <= MAX_SHOCK:
                raise ValueError(
                    f"shock {shock:+.0%} is outside {MIN_SHOCK:+.0%}..{MAX_SHOCK:+.0%}"
                )


@dataclass(frozen=True)
class StressLine:
    key: str
    symbol: str
    sector: str | None
    value_before: Decimal
    shock: float
    rule: str  # "symbol", "sector", "market x beta", "market (beta 1 assumed)" or "none"
    pnl: Decimal
    value_after: Decimal


@dataclass(frozen=True)
class StressResult:
    scenario: Scenario
    lines: list[StressLine]
    total_value_before: Decimal  # includes cash
    pnl: Decimal
    total_value_after: Decimal
    pnl_pct: float  # of total value, including cash
    beta_assumed: list[str]  # symbols for which beta = 1 was assumed


def _rupees(amount: Decimal) -> Decimal:
    return amount.quantize(PAISE, rounding=ROUND_HALF_EVEN)


def holding_shock(exposure: Exposure, scenario: Scenario) -> tuple[float, str]:
    if exposure.symbol in scenario.symbol_shocks:
        return scenario.symbol_shocks[exposure.symbol], "symbol"
    if exposure.sector and exposure.sector in scenario.sector_shocks:
        return scenario.sector_shocks[exposure.sector], "sector"
    if scenario.market_shock is None:
        return 0.0, "none"
    if not scenario.beta_scaled:
        return scenario.market_shock, "market"
    if exposure.beta is None:
        return scenario.market_shock, "market (beta 1 assumed)"
    shock = max(MIN_SHOCK, scenario.market_shock * exposure.beta)
    return shock, "market x beta"


def apply_scenario(
    exposures: Iterable[Exposure], scenario: Scenario, cash: Decimal
) -> StressResult:
    """Revalue every holding under the scenario. Cash is unchanged (it carries no price risk)."""
    lines: list[StressLine] = []
    assumed: list[str] = []
    for exposure in exposures:
        shock, rule = holding_shock(exposure, scenario)
        if rule == "market (beta 1 assumed)":
            assumed.append(exposure.symbol)
        pnl = _rupees(exposure.value * Decimal(repr(shock)))
        lines.append(
            StressLine(
                key=exposure.key,
                symbol=exposure.symbol,
                sector=exposure.sector,
                value_before=exposure.value,
                shock=shock,
                rule=rule,
                pnl=pnl,
                value_after=exposure.value + pnl,
            )
        )
    before = cash + sum((line.value_before for line in lines), Decimal(0))
    pnl_total = sum((line.pnl for line in lines), Decimal(0))
    return StressResult(
        scenario=scenario,
        lines=sorted(lines, key=lambda line: line.pnl),
        total_value_before=before,
        pnl=pnl_total,
        total_value_after=before + pnl_total,
        pnl_pct=float(pnl_total / before) if before > 0 else 0.0,
        beta_assumed=assumed,
    )


def rate_scenario(basis_points: int) -> Scenario:
    scale = basis_points / 100
    direction = "rise" if basis_points > 0 else "cut"
    return Scenario(
        key=f"rates_{'up' if basis_points > 0 else 'down'}_{abs(basis_points)}bp",
        name=f"Rates {'+' if basis_points > 0 else '-'}{abs(basis_points)} bp",
        description=(
            f"A {abs(basis_points)} bp policy-rate {direction}, applied through an illustrative "
            "sector sensitivity table (rate-sensitive sectors move most). Unlisted sectors move "
            f"{RATE_SENSITIVITY_DEFAULT * scale:+.0%}."
        ),
        sector_shocks={
            sector: round(sensitivity * scale, 6)
            for sector, sensitivity in RATE_SENSITIVITY_PER_100BP.items()
        },
        market_shock=RATE_SENSITIVITY_DEFAULT * scale,
        beta_scaled=False,
        illustrative=True,
    )


def builtin_scenarios(largest_holding: str | None) -> list[Scenario]:
    """The fixed library. `largest_holding` names the symbol for the single-stock shock."""
    library = [
        Scenario(
            key="market_down_10",
            name="Market -10%",
            description="NIFTY 50 falls 10%; each holding moves by its beta times -10%.",
            market_shock=-0.10,
        ),
        Scenario(
            key="market_down_20",
            name="Market -20%",
            description=(
                "NIFTY 50 falls 20%, about the size of the March 2020 COVID fall over a few "
                "weeks; each holding moves by its beta times -20%."
            ),
            market_shock=-0.20,
        ),
        Scenario(
            key="it_down_15",
            name="IT sector -15%",
            description="Information Technology stocks fall 15% (e.g. a US tech-spending cut); "
            "everything else is unchanged.",
            sector_shocks={"Information Technology": -0.15},
        ),
        Scenario(
            key="financials_down_15",
            name="Financials -15%",
            description="Financial Services stocks fall 15% (e.g. a credit scare); everything "
            "else is unchanged.",
            sector_shocks={"Financial Services": -0.15},
        ),
        rate_scenario(100),
        rate_scenario(-100),
    ]
    if largest_holding:
        library.insert(
            4,
            Scenario(
                key="largest_holding_down_25",
                name=f"{largest_holding} -25%",
                description=f"The largest holding, {largest_holding}, falls 25% on its own news; "
                "everything else is unchanged.",
                symbol_shocks={largest_holding: -0.25},
            ),
        )
    return library

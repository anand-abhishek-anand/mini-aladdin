"""Seed the instrument universe and benchmarks (idempotent: safe to run on every start-up).

The universe in `app/data/reference/instruments.csv` is a *curated list of large Indian
companies and indices* for learning. It is **not** an official index-membership list (index
constituents change twice a year). Users can register further NSE/BSE symbols through the API.
ISINs are left blank rather than guessed; a licensed reference-data feed would fill them.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Benchmark, Instrument
from app.models.enums import Exchange, InstrumentType

REFERENCE_DIR = Path(__file__).resolve().parents[1] / "data" / "reference"

BENCHMARKS: tuple[tuple[str, str, str, str], ...] = (
    ("NIFTY50", "NIFTY 50", "^NSEI", "50 large-cap NSE companies, free-float market-cap weighted"),
    ("NIFTY100", "NIFTY 100", "^CNX100", "Top 100 NSE companies by free-float market cap"),
    ("NIFTYBANK", "NIFTY BANK", "^NSEBANK", "Most liquid, large Indian banking stocks"),
    ("SENSEX", "S&P BSE SENSEX", "^BSESN", "30 large, liquid BSE-listed companies"),
)


@dataclass(frozen=True)
class SeedResult:
    instruments: int
    benchmarks: int


def seed_reference_data(session: Session) -> SeedResult:
    with (REFERENCE_DIR / "instruments.csv").open(encoding="utf-8", newline="") as handle:
        rows = [
            {
                "symbol": row["symbol"].strip().upper(),
                "exchange": Exchange(row["exchange"]).value,
                "instrument_type": InstrumentType(row["instrument_type"]).value,
                "name": row["name"].strip(),
                "sector": row["sector"].strip() or None,
                "industry": row["industry"].strip() or None,
                "currency": "INR",
            }
            for row in csv.DictReader(handle)
        ]
    stmt = insert(Instrument).values(rows)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["symbol"],
            set_={
                column: stmt.excluded[column]
                for column in ("exchange", "instrument_type", "name", "sector", "industry")
            },
        )
    )
    ids: dict[str, int] = {
        symbol: id_ for symbol, id_ in session.execute(select(Instrument.symbol, Instrument.id))
    }
    benchmark_rows = [
        {"code": code, "name": name, "instrument_id": ids[symbol], "description": description}
        for code, name, symbol, description in BENCHMARKS
    ]
    bench_stmt = insert(Benchmark).values(benchmark_rows)
    session.execute(
        bench_stmt.on_conflict_do_update(
            index_elements=["code"],
            set_={c: bench_stmt.excluded[c] for c in ("name", "instrument_id", "description")},
        )
    )
    session.commit()
    return SeedResult(instruments=len(rows), benchmarks=len(benchmark_rows))

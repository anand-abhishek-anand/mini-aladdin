"""Command-line tools (run from backend/ with the venv active).

python -m app.cli seed-reference
python -m app.cli sync RELIANCE.NS --provider demo --start 2024-01-01
python -m app.cli sync-all --provider yfinance
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date

from app.core.cache import get_cache
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.models.enums import SyncTrigger
from app.providers.registry import get_provider_registry
from app.services.market_data_service import MarketDataService
from app.services.reference_data import seed_reference_data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed-reference", help="Load the instrument universe and benchmarks")
    sync = commands.add_parser("sync", help="Sync one instrument")
    sync.add_argument("symbol")
    sync.add_argument("--provider")
    sync.add_argument("--start", type=date.fromisoformat)
    sync.add_argument("--end", type=date.fromisoformat)
    sync_all = commands.add_parser("sync-all", help="Sync every active instrument")
    sync_all.add_argument("--provider")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    with get_session_factory()() as session:
        if args.command == "seed-reference":
            print(json.dumps(asdict(seed_reference_data(session))))
            return 0
        service = MarketDataService(
            session, registry=get_provider_registry(), cache=get_cache(), settings=settings
        )
        try:
            if args.command == "sync":
                run = service.sync_instrument(
                    args.symbol, provider_name=args.provider, start=args.start, end=args.end
                )
                print(
                    f"{args.symbol.upper()}: {run.status.value} inserted={run.rows_inserted} "
                    f"updated={run.rows_updated} rejected={run.rows_rejected}"
                )
            else:
                summary = service.sync_all(provider_name=args.provider, trigger=SyncTrigger.MANUAL)
                print(json.dumps(asdict(summary), indent=2))
        except AppError as exc:
            print(f"error {exc.code}: {exc.message}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

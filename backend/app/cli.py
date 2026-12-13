"""Command-line tools (run from backend/ with the venv active).

python -m app.cli seed-reference
python -m app.cli sync RELIANCE.NS --provider demo --start 2024-01-01
python -m app.cli sync-all --provider yfinance
python -m app.cli set-role you@example.com ADMIN
python -m app.cli train-models [--task volatility]
python -m app.cli predict
python -m app.cli load-notes
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.cache import get_cache
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.models import User
from app.models.enums import SyncTrigger, UserRole
from app.providers.registry import get_provider_registry
from app.services.auth_service import normalise_email
from app.services.document_service import load_teaching_notes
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
    role = commands.add_parser("set-role", help="Change a registered user's role")
    role.add_argument("email")
    role.add_argument("role", choices=[r.value for r in UserRole])
    train = commands.add_parser("train-models", help="Train, validate and maybe deploy ML models")
    train.add_argument("--task", choices=["outperform", "volatility"], action="append")
    commands.add_parser("predict", help="Refresh forecasts from the deployed ML models")
    commands.add_parser("load-notes", help="Load docs/learning for the assistant to search")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    with get_session_factory()() as session:
        if args.command == "seed-reference":
            print(json.dumps(asdict(seed_reference_data(session))))
            return 0
        if args.command == "load-notes":
            folder = Path(settings.learning_notes_dir)
            print(json.dumps(load_teaching_notes(session, folder)))
            return 0
        if args.command == "set-role":
            return set_role(session, args.email, UserRole(args.role))
        if args.command in {"train-models", "predict"}:
            return run_ml(session, args.command, args.__dict__.get("task"))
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


def run_ml(session: Session, command: str, tasks: list[str] | None) -> int:
    from app.services.ml_service import MLService

    service = MLService(session, get_settings())
    try:
        if command == "predict":
            print(json.dumps(service.predict_all(), indent=2))
            return 0
        for outcome in service.train(tasks or ["outperform", "volatility"]):
            verdict = "beats" if outcome.beats_baseline else "does NOT beat"
            print(
                f"{outcome.name} v{outcome.version}: {outcome.algorithm} {outcome.primary_metric}="
                f"{outcome.model_score:.4f} {verdict} baseline {outcome.baseline_score:.4f} "
                f"-> {outcome.status}"
            )
    except AppError as exc:
        print(f"error {exc.code}: {exc.message}")
        return 1
    return 0


def set_role(session: Session, email: str, role: UserRole) -> int:
    """Roles are changed from the server, never through the public API."""
    user = session.scalar(select(User).where(User.email == normalise_email(email)))
    if user is None:
        print(f"error: no user {email!r}. Register in the web app first.")
        return 1
    user.role = role
    session.commit()
    print(f"{user.email} is now {role.value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

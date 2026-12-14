"""The backend for the browser tests: its own database, demo prices, no outside services.

    python -m tests.e2e_server        (from backend/; Playwright starts it)

The database is dropped and rebuilt on every start, so its name is fixed here and never read from
the configuration: this script cannot touch the development database.
"""

from __future__ import annotations

import os
import secrets

import uvicorn
from sqlalchemy import create_engine, make_url, text

from app.core.config import get_settings

DATABASE = "mini_aladdin_e2e"
PORT = 8010
STAND_IN = "http://127.0.0.1:8011"  # frontend/e2e/gemini-stand-in.mjs


def main() -> None:
    development = make_url(get_settings().database_url)  # same server, same login
    admin = create_engine(development.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    admin.dispose()

    # Environment variables win over .env, so nothing below reaches a real service.
    url = development.set(database=DATABASE).render_as_string(hide_password=False)
    os.environ |= {
        "DATABASE_URL": url,
        "MARKET_DATA_PROVIDER": "demo",
        "REDIS_URL": "",
        "MLFLOW_TRACKING_URI": "",
        "GEMINI_API_KEY": "not-a-real-key",
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "GEMINI_BASE_URL": STAND_IN,
        "LOG_LEVEL": "WARNING",
    }
    get_settings.cache_clear()

    from alembic import command  # after the environment is set

    from app.cli import main as cli
    from tests.conftest import alembic_config

    command.upgrade(alembic_config(url), "head")
    cli(["seed-reference"])
    cli(["load-notes"])
    uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()

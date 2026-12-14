"""Shared pytest fixtures.

Database strategy
-----------------
* Tests use a **separate PostgreSQL database** (TEST_DATABASE_URL), never the dev database.
* At session start the schema is built with the real Alembic migrations (downgrade to base, then
  upgrade to head). That way the migrations themselves are tested, not just the models.
* Each test runs inside a transaction that is rolled back afterwards, so tests are isolated and
  leave no data behind, without dropping tables every time.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.ratelimit import MemoryCounter, RateLimiter
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


def use_own_limits(app: FastAPI) -> None:
    """Count requests per test, not in the Redis of the app that may be running beside it."""
    app.state.limiter = app.state.mcp.limiter = RateLimiter(MemoryCounter())


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["database_url"] = database_url
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = get_settings().test_database_url
    if not url:
        pytest.exit("TEST_DATABASE_URL is not set (see .env.example)", returncode=2)
    if url == get_settings().database_url:
        pytest.exit("TEST_DATABASE_URL must differ from DATABASE_URL", returncode=2)
    return url


@pytest.fixture(scope="session")
def engine(test_database_url: str) -> Iterator[Engine]:
    cfg = alembic_config(test_database_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    eng = create_engine(test_database_url)
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    outer = connection.begin()
    # "create_savepoint": session.commit()/rollback() inside the code under test only affect a
    # SAVEPOINT; the outer transaction is rolled back after the test.
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    use_own_limits(app)
    with TestClient(app) as test_client:
        yield test_client

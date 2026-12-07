"""Database engine and session management (SQLAlchemy 2.0, synchronous).

* The *engine* owns a pool of connections to PostgreSQL. Create it once per process.
* A *session* is a unit of work: you load and change objects, then `commit()` writes all
  changes in **one database transaction** (all or nothing) or `rollback()` discards them.
* `get_db` is a FastAPI dependency that gives each request its own session and always closes it.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,  # test a pooled connection before use; survives DB restarts
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        echo=settings.db_echo,
        # Fail fast (seconds) instead of hanging when the database is unreachable.
        connect_args={"connect_timeout": settings.db_connect_timeout},
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    # expire_on_commit=False: objects stay readable after commit (useful when returning them
    # from an endpoint). autoflush=False: SQL is sent only when we flush or commit.
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

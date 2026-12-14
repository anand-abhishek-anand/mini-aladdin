"""Application configuration.

All settings come from environment variables (or a `.env` file), never from hard-coded values.
`pydantic-settings` reads them, converts them to the right Python types and validates them at
start-up, so a misconfigured deployment fails immediately instead of at the first request.
"""

from __future__ import annotations

from datetime import time
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


# Placeholder only; _production_guards() refuses to start production with it.
_INSECURE_SECRET = "dev-insecure-change-me"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Look for .env next to the backend (when run from backend/) and at the repo root.
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Mini-Aladdin"
    app_version: str = "0.1.0"
    environment: Environment = Environment.DEVELOPMENT
    api_v1_prefix: str = "/api/v1"

    log_level: str = "INFO"
    log_format: str = Field(default="text", pattern="^(text|json)$")

    database_url: str = Field(
        default="postgresql+psycopg://aladdin:aladdin@127.0.0.1:5432/mini_aladdin",
        description="SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@host:5432/db",
    )
    test_database_url: str | None = None
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_echo: bool = False
    db_connect_timeout: int = Field(default=5, ge=1)

    # NoDecode: read the raw string and split on commas ourselves, so the .env file can say
    # CORS_ORIGINS=http://localhost:5173,http://localhost:3000 instead of a JSON list.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    # Used for JWT signing from Milestone 3 onwards. Validated now so production can never
    # start with the development placeholder.
    jwt_secret_key: SecretStr = SecretStr(_INSECURE_SECRET)
    jwt_algorithm: str = Field(default="HS256", pattern="^HS(256|384|512)$")
    jwt_issuer: str = "mini-aladdin"
    # Short-lived access token: if stolen, it is useful for minutes, not days.
    access_token_minutes: int = Field(default=15, ge=1, le=120)
    # Long-lived refresh token, kept in an httpOnly cookie, rotated on every use.
    refresh_token_days: int = Field(default=7, ge=1, le=90)
    refresh_cookie_name: str = "ma_refresh"
    password_min_length: int = Field(default=10, ge=8)

    # --- Limits (Milestone 11). The rules are in core/ratelimit.py. -------------------------
    rate_limits_enabled: bool = True
    max_portfolios_per_user: int = Field(default=50, ge=1)
    max_transactions_per_portfolio: int = Field(default=10_000, ge=1)

    # --- Portfolio ledger (Milestone 3) ---------------------------------------------------
    # A trade price this far from the stored close for that day triggers a warning
    # (typo guard, e.g. 13415 instead of 1341.5). The trade is still recorded.
    trade_price_warning_threshold: float = Field(default=0.10, gt=0, lt=1)

    # --- Analytics (Milestone 4). Documented assumptions, overridable per request. ----------
    # Annual risk-free rate for Sharpe/Sortino/Treynor/alpha. India: the 91-day T-bill yield
    # (RBI auction results) is the usual proxy. Update it when rates move.
    risk_free_rate_annual: float = Field(default=0.065, ge=-0.05, le=0.5)
    trading_days_per_year: int = Field(default=252, ge=200, le=366)
    # Fewer return observations than this → the statistic is reported as unavailable.
    analytics_min_observations: int = Field(default=20, ge=2)
    analytics_rolling_window: int = Field(default=63, ge=5, le=504)  # ~3 months
    # A position may be marked with a close at most this many trading days old.
    valuation_max_stale_days: int = Field(default=5, ge=0, le=30)

    # --- Risk (Milestone 5) ---------------------------------------------------------------
    # Fewer daily returns than this and VaR is refused: a 99% tail of 30 days is 0.3 days.
    risk_min_observations: int = Field(default=60, ge=20)
    risk_lookback_days: int = Field(default=365, ge=90, le=3650)  # calendar days of history
    risk_simulations: int = Field(default=10_000, ge=1_000, le=200_000)

    # --- Machine learning (Milestone 6) ----------------------------------------------------
    # MLflow tracking server (experiments + model registry). Empty: training is refused with
    # MLFLOW_UNAVAILABLE rather than writing models somewhere unexpected.
    mlflow_tracking_uri: str | None = None
    # Models learn from real prices only; "demo" exists for the automated tests.
    ml_price_source: str = Field(default="yfinance", pattern="^(yfinance|demo)$")
    ml_min_train_days: int = Field(default=504, ge=60, le=2520)  # first fold: ~2 years
    ml_test_days: int = Field(default=63, ge=5, le=252)  # each walk-forward test block: ~1 quarter
    ml_random_seed: int = 42

    # --- AI assistant (Milestone 9) --------------------------------------------------------
    # Google Gemini key (https://aistudio.google.com/apikey). Empty: the assistant is off, and
    # nothing is ever sent. On the free tier Google may use prompts to improve its products.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-3.5-flash-lite", pattern=r"^[a-z0-9.\-]+$")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    llm_timeout_seconds: float = Field(default=45, gt=0, le=110)  # nginx gives up at 120
    # Every account shares the one Gemini key, so one person must not use up the day for all.
    assistant_daily_questions_per_user: int = Field(default=30, ge=1)
    assistant_daily_questions_total: int = Field(default=150, ge=1)
    assistant_max_tool_rounds: int = Field(default=3, ge=1, le=6)
    # The teaching notes everyone can search. Docker mounts them elsewhere.
    learning_notes_dir: str = str(Path(__file__).resolve().parents[3] / "docs" / "learning")
    upload_max_bytes: int = Field(default=5_000_000, ge=1_000, le=50_000_000)
    upload_max_pages: int = Field(default=300, ge=1, le=2_000)
    upload_read_seconds: float = Field(default=30, gt=0, le=110)  # then a PDF is given up
    upload_max_documents: int = Field(default=20, ge=1, le=1_000)  # per user
    # Host headers the MCP endpoint accepts (DNS-rebinding protection). ":*" = any port; the bare
    # names are needed too, because nginx passes the host on without its port.
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = [
        "localhost",
        "localhost:*",
        "127.0.0.1",
        "127.0.0.1:*",
    ]

    # --- Market data (Milestone 2). Assumptions are configuration, not code. ---------------
    market_data_provider: str = Field(default="yfinance", pattern="^(yfinance|demo)$")
    market_data_default_history_years: int = Field(default=5, ge=1, le=30)
    # On re-sync, re-fetch this many days before the last stored bar so late corrections
    # by the provider (revised volumes, adjusted closes) are picked up.
    market_data_resync_overlap_days: int = Field(default=7, ge=0, le=60)
    # |daily close-to-close move| above this is flagged. NSE price bands for most stocks
    # are 2-20%, so a bigger move usually means bad data or a corporate action.
    market_data_max_daily_move_equity: float = Field(default=0.20, gt=0, lt=1)
    market_data_max_daily_move_index: float = Field(default=0.10, gt=0, lt=1)
    market_data_stale_run_days: int = Field(default=5, ge=2)
    # NSE closes 15:30 IST; Yahoo's end-of-day bar is reliably available a while later.
    market_data_available_after_ist: time = time(18, 0)
    market_sync_hour_ist: int = Field(default=18, ge=0, le=23)
    market_sync_minute_ist: int = Field(default=30, ge=0, le=59)
    market_sync_pause_seconds: float = Field(default=1.0, ge=0)  # be polite to the provider
    yfinance_timeout_seconds: float = Field(default=20, gt=0)
    yfinance_max_retries: int = Field(default=2, ge=0, le=5)

    # --- Redis: cache + Celery broker. Optional: without it, caching is simply disabled
    # and background jobs cannot be queued (synchronous sync still works). ---------------------
    redis_url: str | None = None
    cache_ttl_seconds: int = Field(default=600, ge=1)

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _blank_key(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("cors_origins", "mcp_allowed_hosts", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level: {value}")
        return level

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.environment is Environment.PRODUCTION:
            if self.jwt_secret_key.get_secret_value() == _INSECURE_SECRET:
                raise ValueError("JWT_SECRET_KEY must be set to a strong secret in production")
            if len(self.jwt_secret_key.get_secret_value()) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origins are not allowed in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    """Return one shared Settings instance (read the environment once)."""
    return Settings()

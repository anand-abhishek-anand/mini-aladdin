"""Application configuration.

All settings come from environment variables (or a `.env` file), never from hard-coded values.
`pydantic-settings` reads them, converts them to the right Python types and validates them at
start-up, so a misconfigured deployment fails immediately instead of at the first request.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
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

    @field_validator("cors_origins", mode="before")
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

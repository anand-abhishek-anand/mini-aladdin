import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings


def _settings(**overrides: object) -> Settings:
    # _env_file=None: ignore the developer's .env so the test is deterministic.
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def test_cors_origins_are_split_from_comma_separated_string() -> None:
    settings = _settings(cors_origins="http://a.test, http://b.test")
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_log_level_is_normalised_and_validated() -> None:
    assert _settings(log_level="debug").log_level == "DEBUG"
    with pytest.raises(ValidationError):
        _settings(log_level="loud")


def test_production_rejects_default_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        _settings(environment=Environment.PRODUCTION)


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="Wildcard"):
        _settings(
            environment=Environment.PRODUCTION,
            jwt_secret_key="x" * 48,
            cors_origins="*",
        )


def test_valid_production_settings() -> None:
    settings = _settings(
        environment=Environment.PRODUCTION,
        jwt_secret_key="x" * 48,
        cors_origins="https://app.example.com",
    )
    assert settings.is_production

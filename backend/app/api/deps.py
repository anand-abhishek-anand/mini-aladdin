"""Shared FastAPI dependencies (overridable in tests via app.dependency_overrides)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.cache import Cache, get_cache
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import AuthenticationError, ForbiddenError
from app.core.ratelimit import (
    CALCULATIONS_USER,
    REQUESTS_USER,
    SYNC_ALL,
    SYNC_USER,
    UPLOADS_USER,
    RateLimiter,
    get_limiter,
)
from app.core.tokens import decode_access_token
from app.models import User
from app.models.enums import UserRole
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.services.auth_service import AuthService
from app.services.market_data_service import MarketDataService

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]

Limiter = Annotated[RateLimiter, Depends(get_limiter)]

# auto_error=False: we raise our own 401 with the standard error envelope. In Swagger, click
# "Authorize" and paste the access_token returned by POST /auth/login.
_bearer = HTTPBearer(auto_error=False, description="Access token from POST /api/v1/auth/login")


def get_current_user(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Verify the access token and load the user it names.

    The token is checked first (signature, expiry); the database lookup then makes sure the
    account still exists and is active, so a deactivated user is locked out immediately rather
    than when their token expires.
    """
    if credentials is None:
        raise AuthenticationError("Sign in to use this endpoint", code="NOT_AUTHENTICATED")
    claims = decode_access_token(credentials.credentials, settings)
    user = db.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Account not found or disabled", code="INVALID_TOKEN")
    get_limiter(request).check(REQUESTS_USER, str(user.id))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> User:
    if user.role is not UserRole.ADMIN:
        raise ForbiddenError("This action needs the ADMIN role", code="ADMIN_REQUIRED")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


# Used as `dependencies=[CALCULATION]` on the endpoints that cost something.
def _calculation(user: CurrentUser, limiter: Limiter) -> None:
    limiter.check(CALCULATIONS_USER, str(user.id))


def _upload(user: CurrentUser, limiter: Limiter) -> None:
    limiter.check(UPLOADS_USER, str(user.id))


def _price_update(user: CurrentUser, limiter: Limiter) -> None:
    limiter.check(SYNC_USER, str(user.id))
    limiter.check(SYNC_ALL)


CALCULATION = Depends(_calculation)
UPLOAD = Depends(_upload)
PRICE_UPDATE = Depends(_price_update)


def get_auth_service(db: DbSession, settings: AppSettings) -> AuthService:
    return AuthService(db, settings)


AuthSvc = Annotated[AuthService, Depends(get_auth_service)]


def get_market_service(
    db: DbSession,
    settings: AppSettings,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    cache: Annotated[Cache, Depends(get_cache)],
) -> MarketDataService:
    return MarketDataService(db, registry=registry, cache=cache, settings=settings)


MarketService = Annotated[MarketDataService, Depends(get_market_service)]

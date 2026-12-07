"""Access tokens (JWT) and refresh tokens (random strings).

Access token: a signed JSON Web Token. The server does not store it: the HMAC signature proves
the server issued it, and `exp` limits its life to minutes. Because it cannot be revoked
before it expires, it is kept short-lived.

Refresh token: 256 random bits, given to the browser in an httpOnly cookie (JavaScript cannot
read it, so an XSS bug cannot steal it). The server stores only its SHA-256 hash, so it *can*
be revoked (logout, reuse detection). Hashing is fine here without a slow KDF like Argon2,
because the token is random with 256 bits of entropy: there is no dictionary to guess from.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.models.enums import UserRole

ACCESS_TOKEN_TYPE = "access"  # noqa: S105 (a claim value, not a password)


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    role: UserRole
    token_id: str
    expires_at: datetime


def create_access_token(
    user_id: uuid.UUID, role: UserRole, settings: Settings, *, now: datetime | None = None
) -> tuple[str, int]:
    """Return (token, lifetime in seconds)."""
    issued = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.access_token_minutes)
    claims = {
        "sub": str(user_id),
        "role": role.value,
        "type": ACCESS_TOKEN_TYPE,
        "iss": settings.jwt_issuer,
        "iat": issued,
        "exp": issued + lifetime,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(
        claims, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            # A fixed list. Accepting whatever `alg` the token names is how the classic
            # "alg: none" forgery works.
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Your session has expired", code="TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid access token", code="INVALID_TOKEN") from exc

    if claims.get("type") != ACCESS_TOKEN_TYPE:
        raise AuthenticationError("Invalid access token", code="INVALID_TOKEN")
    try:
        return AccessClaims(
            user_id=uuid.UUID(claims["sub"]),
            role=UserRole(claims["role"]),
            token_id=claims["jti"],
            expires_at=datetime.fromtimestamp(claims["exp"], UTC),
        )
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid access token", code="INVALID_TOKEN") from exc


def new_refresh_token() -> tuple[str, str]:
    """Return (raw token for the cookie, hash for the database)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_refresh_token(raw)


def hash_refresh_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()

"""Tokens that let an outside AI app (Claude Desktop, VS Code) use the tools over MCP.

They open the MCP server only. The web API accepts session tokens only, so a leaked MCP token can
read and calculate, but cannot record a trade, delete anything or create another token.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError, DomainValidationError, NotFoundError
from app.core.logging import request_id_ctx
from app.models import ApiToken, AuditLog, User

PREFIX = "mat_"  # recognisable, so secret scanners (and people) can spot a leaked one
MAX_ACTIVE = 10


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class TokenService:
    def __init__(self, session: Session, user: User) -> None:
        self.session = session
        self.user = user

    def create(self, name: str, days: int) -> tuple[ApiToken, str]:
        """Return (row, token). The token cannot be shown again: only its hash is stored."""
        if len(self.active()) >= MAX_ACTIVE:
            raise DomainValidationError(
                f"You can have {MAX_ACTIVE} active tokens. Revoke one first.",
                code="TOO_MANY_TOKENS",
            )
        raw = PREFIX + secrets.token_urlsafe(32)
        token = ApiToken(
            id=uuid.uuid4(),
            user_id=self.user.id,
            name=name.strip(),
            prefix=raw[:10],
            token_hash=_hash(raw),
            expires_at=datetime.now(UTC) + timedelta(days=days),
        )
        self.session.add(token)
        self._audit("api_token.create", token)
        self.session.commit()
        return token, raw

    def active(self) -> list[ApiToken]:
        return list(
            self.session.scalars(
                select(ApiToken)
                .where(
                    ApiToken.user_id == self.user.id,
                    ApiToken.revoked_at.is_(None),
                    ApiToken.expires_at > datetime.now(UTC),
                )
                .order_by(ApiToken.created_at.desc())
            )
        )

    def revoke(self, token_id: uuid.UUID) -> None:
        token = next((t for t in self.active() if t.id == token_id), None)
        if token is None:
            raise NotFoundError("Token not found", code="TOKEN_NOT_FOUND")
        token.revoked_at = datetime.now(UTC)
        self._audit("api_token.revoke", token)
        self.session.commit()

    def _audit(self, action: str, token: ApiToken) -> None:
        self.session.add(
            AuditLog(
                user_id=self.user.id,
                action=action,
                entity_type="api_token",
                entity_id=str(token.id),
                details={"name": token.name},
                request_id=request_id_ctx.get(),
            )
        )


def authenticate(session: Session, raw: str) -> tuple[User, ApiToken]:
    """The user behind a token. Checked on every call, so revoking works at once."""
    token = (
        session.scalar(select(ApiToken).where(ApiToken.token_hash == _hash(raw)))
        if raw.startswith(PREFIX)
        else None
    )
    now = datetime.now(UTC)
    if token is None or token.revoked_at is not None or token.expires_at <= now:
        raise AuthenticationError("Invalid, expired or revoked token", code="INVALID_TOKEN")
    user = session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Account not found or disabled", code="INVALID_TOKEN")
    token.last_used_at = now
    return user, token

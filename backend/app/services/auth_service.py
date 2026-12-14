"""Registration, login, refresh-token rotation and logout."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import NoReturn

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AuthenticationError, ConflictError, DomainValidationError
from app.core.logging import request_id_ctx
from app.core.security import hash_password, password_needs_rehash, verify_password
from app.core.tokens import create_access_token, hash_refresh_token, new_refresh_token
from app.models import AuditLog, RefreshToken, User

logger = logging.getLogger(__name__)

# Verifying against this when the email is unknown makes "no such user" take as long as
# "wrong password", so response timing does not reveal which emails are registered.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")
_INVALID_LOGIN = "Invalid email or password"
MAX_PASSWORD_LENGTH = 128


@dataclass(frozen=True)
class ClientInfo:
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class AuthSession:
    """What a successful login or refresh hands back to the API layer."""

    user: User
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_at: datetime


def normalise_email(email: str) -> str:
    return email.strip().lower()


def check_password_policy(password: str, email: str, min_length: int) -> None:
    """Length over complexity rules (NIST SP 800-63B): a long passphrase beats `P@ssw0rd1`."""
    if len(password) < min_length:
        raise DomainValidationError(
            f"Password must be at least {min_length} characters", code="WEAK_PASSWORD"
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise DomainValidationError(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters", code="WEAK_PASSWORD"
        )
    if password.strip().lower() in {email, email.split("@")[0]}:
        raise DomainValidationError("Password must not be your email", code="WEAK_PASSWORD")
    if len(set(password)) < 4:
        raise DomainValidationError("Password is too repetitive", code="WEAK_PASSWORD")


class AuthService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.session = session
        self.settings = settings
        self.now = now

    # --- registration and login ---------------------------------------------------------

    def register(self, email: str, password: str, full_name: str) -> User:
        email = normalise_email(email)
        check_password_policy(password, email, self.settings.password_min_length)
        if self.session.scalar(select(User.id).where(User.email == email)):
            raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN")
        user = User(email=email, password_hash=hash_password(password), full_name=full_name.strip())
        self.session.add(user)
        self.session.flush()
        self._audit("auth.register", user.id, entity_id=str(user.id))
        self.session.commit()
        return user

    def login(self, email: str, password: str, client: ClientInfo) -> AuthSession:
        email = normalise_email(email)
        user = self.session.scalar(select(User).where(User.email == email))
        if user is None:
            verify_password(password, _DUMMY_HASH)
            self._fail_login(email, client, reason="unknown_email")
        if not verify_password(password, user.password_hash):
            self._fail_login(email, client, reason="bad_password", user_id=user.id)
        if not user.is_active:
            self._fail_login(email, client, reason="inactive", user_id=user.id)

        if password_needs_rehash(user.password_hash):  # hashing parameters were strengthened
            user.password_hash = hash_password(password)
        user.last_login_at = self.now()
        result = self._start_session(user, uuid.uuid4(), client)
        self._audit("auth.login", user.id, entity_id=str(user.id), client=client)
        self.session.commit()
        return result

    def _fail_login(
        self, email: str, client: ClientInfo, *, reason: str, user_id: uuid.UUID | None = None
    ) -> NoReturn:
        self._audit(
            "auth.login_failed", user_id, details={"email": email, "reason": reason}, client=client
        )
        self.session.commit()
        # Same message for every reason: the client must not learn which part was wrong.
        raise AuthenticationError(_INVALID_LOGIN, code="INVALID_CREDENTIALS")

    # --- refresh tokens -------------------------------------------------------------------

    def refresh(self, raw_token: str | None, client: ClientInfo) -> AuthSession:
        if not raw_token:
            raise AuthenticationError("Not signed in", code="NO_REFRESH_TOKEN")
        token = self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
            .with_for_update()  # two tabs refreshing at once must not both succeed
        )
        if token is None:
            raise AuthenticationError("Not signed in", code="INVALID_REFRESH_TOKEN")

        now = self.now()
        if token.revoked_at is not None:
            # A rotated-away token came back: it was copied. Kill every session in its family.
            self._revoke_family(token.family_id, now)
            self._audit(
                "auth.refresh_reuse",
                token.user_id,
                details={"family_id": str(token.family_id)},
                client=client,
            )
            self.session.commit()
            logger.warning("refresh token reuse detected for user %s", token.user_id)
            raise AuthenticationError(
                "Session revoked for security reasons; please sign in again",
                code="REFRESH_TOKEN_REUSED",
            )
        if token.expires_at <= now:
            raise AuthenticationError(
                "Session expired; please sign in again", code="SESSION_EXPIRED"
            )

        user = self.session.get(User, token.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Not signed in", code="INVALID_REFRESH_TOKEN")

        token.revoked_at = now
        result = self._start_session(user, token.family_id, client, previous=token)
        self.session.commit()
        return result

    def logout(self, raw_token: str | None, user_id: uuid.UUID | None = None) -> None:
        """Revoke this browser's session family. Idempotent: logging out twice is fine."""
        if raw_token:
            token = self.session.scalar(
                select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
            )
            if token is not None:
                self._revoke_family(token.family_id, self.now())
                self._audit("auth.logout", token.user_id, entity_id=str(token.user_id))
        self.session.commit()

    # --- account --------------------------------------------------------------------------

    def rename(self, user: User, full_name: str) -> User:
        user.full_name = full_name.strip()
        self._audit("auth.profile_update", user.id, entity_id=str(user.id))
        self.session.commit()
        return user

    def change_password(
        self, user: User, current: str, new: str, client: ClientInfo
    ) -> AuthSession:
        """Asks for the current password again: an unlocked laptop must not be enough."""
        if not verify_password(current, user.password_hash):
            self._audit("auth.password_change_failed", user.id, client=client)
            self.session.commit()
            # Not a 401: the browser would take that as "session expired" and sign in again.
            raise DomainValidationError("The current password is not right", code="WRONG_PASSWORD")
        check_password_policy(new, user.email, self.settings.password_min_length)
        if current == new:
            raise DomainValidationError(
                "The new password is the same as the current one", code="WEAK_PASSWORD"
            )
        user.password_hash = hash_password(new)
        # Whoever knew the old password may be signed in somewhere: end every session, then
        # start a fresh one for this browser.
        self._revoke_all(user.id)
        result = self._start_session(user, uuid.uuid4(), client)
        self._audit("auth.password_change", user.id, entity_id=str(user.id), client=client)
        self.session.commit()
        return result

    def logout_everywhere(self, user: User) -> None:
        self._revoke_all(user.id)
        self._audit("auth.logout_all", user.id, entity_id=str(user.id))
        self.session.commit()

    def _revoke_all(self, user_id: uuid.UUID) -> None:
        self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=self.now())
        )

    def _start_session(
        self,
        user: User,
        family_id: uuid.UUID,
        client: ClientInfo,
        previous: RefreshToken | None = None,
    ) -> AuthSession:
        raw, digest = new_refresh_token()
        expires_at = self.now() + timedelta(days=self.settings.refresh_token_days)
        token = RefreshToken(
            user_id=user.id,
            family_id=family_id,
            token_hash=digest,
            expires_at=expires_at,
            user_agent=(client.user_agent or "")[:255] or None,
            ip_address=client.ip_address,
        )
        self.session.add(token)
        self.session.flush()
        if previous is not None:
            previous.replaced_by_id = token.id
        access, expires_in = create_access_token(user.id, user.role, self.settings, now=self.now())
        return AuthSession(user, access, expires_in, raw, expires_at)

    def _revoke_family(self, family_id: uuid.UUID, now: datetime) -> None:
        self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    def _audit(
        self,
        action: str,
        user_id: uuid.UUID | None,
        *,
        entity_id: str | None = None,
        details: dict[str, str] | None = None,
        client: ClientInfo | None = None,
    ) -> None:
        self.session.add(
            AuditLog(
                user_id=user_id,
                action=action,
                entity_type="user",
                entity_id=entity_id,
                details=details or {},
                ip_address=client.ip_address if client else None,
                request_id=request_id_ctx.get(),
            )
        )

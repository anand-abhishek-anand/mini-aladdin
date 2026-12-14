"""Request/response models for authentication."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import UserRole


class RegisterRequest(BaseModel):
    email: EmailStr
    # Upper bound stops someone sending a 10 MB "password" to burn CPU in the hasher.
    password: str = Field(min_length=1, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200, pattern=r"\S")


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    created_at: datetime
    last_login_at: datetime | None


class TokenResponse(BaseModel):
    """The refresh token is *not* here: it travels only in an httpOnly cookie."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105 (OAuth2 token type name, not a secret)
    expires_in: int = Field(description="Access-token lifetime in seconds")
    user: UserOut

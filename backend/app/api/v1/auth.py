"""Register, log in, refresh and log out.

Flow for the web app:
1. POST /auth/login → JSON access token (kept in memory) + refresh token in an httpOnly cookie.
2. Every API call sends `Authorization: Bearer <access token>`.
3. When the access token expires (15 min), POST /auth/refresh: the browser sends the cookie
   automatically, the server rotates it and returns a new access token.
4. On page reload the in-memory token is gone, so the app calls /auth/refresh first.

The cookie is `SameSite=Strict` and scoped to `/api/v1/auth`, so it is never sent to other
endpoints or on cross-site requests (CSRF protection), and `HttpOnly`, so scripts cannot read it.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from app.api.deps import AppSettings, AuthSvc, CurrentUser, Limiter
from app.core import ratelimit as rl
from app.core.config import Settings
from app.schemas.auth import (
    LoginRequest,
    PasswordChange,
    ProfileUpdate,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.auth_service import AuthSession, ClientInfo, normalise_email

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE_PATH = "/api/v1/auth"


def _client(request: Request) -> ClientInfo:
    return ClientInfo(
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def _issue(response: Response, session: AuthSession, settings: Settings) -> TokenResponse:
    response.set_cookie(
        settings.refresh_cookie_name,
        session.refresh_token,
        max_age=settings.refresh_token_days * 24 * 3600,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,  # HTTPS-only in production; local dev is plain HTTP
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"  # tokens must not be cached by proxies
    return TokenResponse(
        access_token=session.access_token,
        expires_in=session.expires_in,
        user=UserOut.model_validate(session.user),
    )


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
)
def register(body: RegisterRequest, request: Request, auth: AuthSvc, limiter: Limiter) -> UserOut:
    limiter.check(rl.REGISTER_ADDRESS, rl.address(request))
    limiter.check(rl.REGISTER_ALL)
    user = auth.register(body.email, body.password, body.full_name)
    return UserOut.model_validate(user)


@router.post("/login", response_model=TokenResponse, summary="Log in with email and password")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    auth: AuthSvc,
    settings: AppSettings,
    limiter: Limiter,
) -> TokenResponse:
    # Before the password is checked: hashing is slow on purpose, so it must be limited too.
    ip, email = rl.address(request), normalise_email(body.email)
    limiter.check(rl.LOGIN_ADDRESS, ip)
    limiter.check(rl.LOGIN_PAIR, f"{ip}|{email}")
    limiter.check(rl.LOGIN_ACCOUNT, email)
    return _issue(response, auth.login(body.email, body.password, _client(request)), settings)


@router.post(
    "/refresh", response_model=TokenResponse, summary="New access token from the refresh cookie"
)
def refresh(
    request: Request, response: Response, auth: AuthSvc, settings: AppSettings, limiter: Limiter
) -> TokenResponse:
    limiter.check(rl.REFRESH_ADDRESS, rl.address(request))
    raw = request.cookies.get(settings.refresh_cookie_name)
    return _issue(response, auth.refresh(raw, _client(request)), settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Log out this browser")
def logout(request: Request, response: Response, auth: AuthSvc, settings: AppSettings) -> None:
    auth.logout(request.cookies.get(settings.refresh_cookie_name))
    response.delete_cookie(settings.refresh_cookie_name, path=COOKIE_PATH)


@router.get("/me", response_model=UserOut, summary="The signed-in user")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut, summary="Change your name")
def rename(body: ProfileUpdate, user: CurrentUser, auth: AuthSvc) -> UserOut:
    return UserOut.model_validate(auth.rename(user, body.full_name))


@router.post(
    "/password",
    response_model=TokenResponse,
    summary="Change your password and sign out every other browser",
)
def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    user: CurrentUser,
    auth: AuthSvc,
    settings: AppSettings,
    limiter: Limiter,
) -> TokenResponse:
    limiter.check(rl.PASSWORD_USER, str(user.id))
    session = auth.change_password(user, body.current_password, body.new_password, _client(request))
    return _issue(response, session, settings)


@router.post(
    "/logout-all", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out every browser"
)
def logout_everywhere(
    response: Response, user: CurrentUser, auth: AuthSvc, settings: AppSettings
) -> None:
    auth.logout_everywhere(user)
    response.delete_cookie(settings.refresh_cookie_name, path=COOKIE_PATH)

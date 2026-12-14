"""Application errors and their HTTP mapping.

Services raise *domain* errors (e.g. `InsufficientDataError`), which know nothing about HTTP.
The handlers registered here turn every error into one consistent JSON shape:

    {"error": {"code": "INSUFFICIENT_HISTORY", "message": "...", "details": {...},
               "request_id": "..."}}

Unexpected exceptions become a generic 500. The stack trace is logged but never sent to the
client, because it can leak internals.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for expected, user-facing errors."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "APP_ERROR"
    headers: dict[str, str] | None = None

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details or {}


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "CONFLICT"


class DomainValidationError(AppError):
    """Business-rule violation, e.g. selling more shares than held."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "DOMAIN_VALIDATION_ERROR"


class InsufficientDataError(AppError):
    """Not enough observations to compute a metric reliably; we refuse rather than guess."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "INSUFFICIENT_DATA"


class AuthenticationError(AppError):
    """Missing, expired or invalid credentials. The client should (re-)authenticate."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "NOT_AUTHENTICATED"
    headers = {"WWW-Authenticate": "Bearer"}  # noqa: RUF012 (constant, never mutated)


class ForbiddenError(AppError):
    """Authenticated, but the role does not allow this action.

    Not used for other users' resources: those return 404, so an attacker cannot even learn
    that a portfolio id exists.
    """

    status_code = status.HTTP_403_FORBIDDEN
    code = "FORBIDDEN"


class ExternalServiceError(AppError):
    """An upstream provider (market data, LLM) failed or is unavailable."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "EXTERNAL_SERVICE_ERROR"


class ServiceUnavailableError(AppError):
    """A required internal dependency (job queue, cache, worker) is not available."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "SERVICE_UNAVAILABLE"


class RateLimitedError(AppError):
    """Too many requests. `Retry-After` tells programs how many seconds to wait."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "RATE_LIMITED"

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message, details={"retry_after_seconds": retry_after})
        self.headers = {"Retry-After": str(retry_after)}


def _error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": request_id_ctx.get(),
        }
    }


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    logger.info("app error %s: %s", exc.code, exc.message)
    return JSONResponse(
        _error_body(exc.code, exc.message, exc.details),
        status_code=exc.status_code,
        headers=exc.headers,
    )


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [
        {"loc": list(err.get("loc", [])), "msg": err.get("msg"), "type": err.get("type")}
        for err in exc.errors()
    ]
    return JSONResponse(
        _error_body("REQUEST_VALIDATION_ERROR", "Request validation failed", {"errors": errors}),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


async def _http_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 401: "NOT_AUTHENTICATED"}.get(
        exc.status_code, "HTTP_ERROR"
    )
    return JSONResponse(
        _error_body(code, str(exc.detail)), status_code=exc.status_code, headers=exc.headers
    )


async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error", exc_info=exc)
    return JSONResponse(
        _error_body("INTERNAL_ERROR", "An unexpected error occurred"),
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(Exception, _unhandled_handler)

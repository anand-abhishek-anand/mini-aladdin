"""FastAPI application factory.

Run locally from the `backend/` folder:
    uvicorn app.main:app --reload
Swagger UI:  http://localhost:8000/docs
ReDoc:       http://localhost:8000/redoc
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.ai.mcp.server import McpEndpoint
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import register_middleware
from app.core.ratelimit import build_limiter
from app.schemas.errors import ErrorResponse

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Educational prototype. Not investment advice. Does not execute trades. "
    "Market data from unofficial sources is delayed/historical and labelled as such."
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    limiter = build_limiter(settings)
    mcp = McpEndpoint(settings, limiter)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "starting %s %s (%s)",
            settings.app_name,
            settings.app_version,
            settings.environment.value,
        )
        async with mcp.manager.run():
            yield
        logger.info("shutting down")

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.app_version,
        description=DISCLAIMER,
        lifespan=lifespan,
        # The API description is for developers; strangers on a public site do not need the map.
        openapi_url=None if settings.is_production else "/openapi.json",
        # Every endpoint documents the shared error envelope for client/server errors.
        responses={
            422: {"model": ErrorResponse, "description": "Validation error"},
            500: {"model": ErrorResponse, "description": "Internal error"},
        },
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    register_middleware(app)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    # Not a normal router: MCP is its own protocol, with its own tokens (token_service).
    # A Route, not mount(): mount would answer /mcp with a redirect to /mcp/.
    app.router.routes.append(Route(f"{settings.api_v1_prefix}/mcp", mcp, include_in_schema=False))
    app.state.mcp = mcp
    app.state.limiter = limiter

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {"app": settings.app_name, "docs": "/docs", "health": "/api/v1/health/live"}

    return app


app = create_app()

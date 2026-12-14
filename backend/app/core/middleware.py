"""Request-ID and access-log middleware.

Each request gets an id (taken from an incoming `X-Request-ID` header if it looks valid,
otherwise generated). The id goes into a context variable read by the log filter, and it is
returned as a response header.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.core.logging import request_id_ctx

logger = logging.getLogger("app.access")
_VALID_ID = re.compile(r"^[A-Za-z0-9\-]{8,64}$")


def register_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        # Each request runs in its own asyncio task with its own copy of the context, so the
        # value cannot leak into other requests. We deliberately do not reset it: the 500
        # handler (which runs after this function exits on a crash) still needs it.
        request_id_ctx.set(request_id)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/api/"):
            # Portfolio figures must not stay in a shared cache, and JSON is never a web page.
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        logger.info(
            "%s %s -> %s (%.1f ms)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

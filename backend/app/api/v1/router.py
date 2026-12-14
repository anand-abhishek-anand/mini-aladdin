from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.api.v1 import (
    analytics,
    assistant,
    auth,
    health,
    instruments,
    market_data,
    ml,
    optimization,
    portfolios,
    reports,
    risk,
)

api_router = APIRouter()
# Public: health probes (for Docker/Kubernetes) and the auth endpoints themselves.
api_router.include_router(health.router)
api_router.include_router(auth.router)

# Everything else needs a valid access token.
_signed_in = [Depends(get_current_user)]
api_router.include_router(instruments.router, dependencies=_signed_in)
api_router.include_router(market_data.router, dependencies=_signed_in)
api_router.include_router(portfolios.router, dependencies=_signed_in)
api_router.include_router(analytics.router, dependencies=_signed_in)
api_router.include_router(risk.router, dependencies=_signed_in)
api_router.include_router(ml.router, dependencies=_signed_in)
api_router.include_router(optimization.router, dependencies=_signed_in)
api_router.include_router(assistant.router, dependencies=_signed_in)
api_router.include_router(reports.router, dependencies=_signed_in)

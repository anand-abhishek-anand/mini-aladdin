from fastapi import APIRouter

from app.api.v1 import health, instruments, market_data

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(instruments.router)
api_router.include_router(market_data.router)

from fastapi import APIRouter

from app.api.routes import chat, health, jobs, repositories
from app.api.v1.router import v1_router
from app.core.config import get_settings

settings = get_settings()

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(repositories.router, prefix="/api")
api_router.include_router(jobs.router, prefix="/api")
api_router.include_router(chat.router, prefix="/api")
api_router.include_router(v1_router, prefix=settings.API_V1_PREFIX)

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.core.cache import RedisCacheService, get_cache_service
from app.core.config import Settings, get_settings
from app.db.session import get_engine
from app.schemas.common import APIResponse, HealthData

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=APIResponse[HealthData],
    summary="Health Check",
    description="Verify that the RepoMind API service is running and responsive.",
)
async def health_check(
    settings: Settings = Depends(get_settings),
) -> APIResponse[HealthData]:
    """Return service health metadata."""
    return APIResponse(
        message="Service is healthy",
        data=HealthData(
            status="ok",
            app=settings.APP_NAME,
            version=settings.APP_VERSION,
            environment=settings.APP_ENV,
        ),
    )


@router.get(
    "/health/ready",
    response_model=APIResponse[dict[str, Any]],
    summary="Production Readiness Check",
    description="Verify database and cache dependency readiness without exposing credentials.",
)
async def readiness_check(
    settings: Settings = Depends(get_settings),
    cache: RedisCacheService = Depends(get_cache_service),
) -> APIResponse[dict[str, Any]]:
    """Check PostgreSQL and Redis readiness."""
    db_status = "ok"
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_status = "unavailable"

    redis_status = "disabled"
    if settings.REDIS_ENABLED:
        client = cache._get_client()
        try:
            if client is not None and client.ping():
                redis_status = "ok"
            else:
                redis_status = "unavailable"
        except Exception:
            redis_status = "unavailable"

    overall = "ok" if db_status == "ok" else "degraded"
    return APIResponse(
        message="Readiness check completed",
        data={
            "status": overall,
            "environment": settings.APP_ENV,
            "dependencies": {
                "postgres": db_status,
                "redis": redis_status,
            },
        },
    )

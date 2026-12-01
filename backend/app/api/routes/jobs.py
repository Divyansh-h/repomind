from fastapi import APIRouter, Depends

from app.schemas.common import APIResponse, ErrorResponse
from app.schemas.jobs import IngestionJobStatusData
from app.services.background_jobs import (
    BackgroundIngestionManager,
    get_background_ingestion_manager,
)

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.get(
    "/{job_id}",
    response_model=APIResponse[IngestionJobStatusData],
    responses={
        404: {"model": ErrorResponse, "description": "Ingestion job not found"},
    },
    summary="Get Background Ingestion Job Status",
    description="Retrieve current status, progress percentage, stage, and metrics for an ingestion job.",
)
async def get_ingestion_job_status(
    job_id: str,
    job_manager: BackgroundIngestionManager = Depends(get_background_ingestion_manager),
) -> APIResponse[IngestionJobStatusData]:
    """Fetch current status and progress for an ingestion job."""
    job = job_manager.get_job(job_id)
    return APIResponse(
        message="Ingestion job status retrieved",
        data=job,
    )


@router.post(
    "/{job_id}/retry",
    response_model=APIResponse[IngestionJobStatusData],
    responses={
        400: {"model": ErrorResponse, "description": "Only failed jobs can be retried"},
        404: {"model": ErrorResponse, "description": "Ingestion job not found"},
        409: {"model": ErrorResponse, "description": "Another active job is running for this repository"},
    },
    summary="Retry Failed Ingestion Job",
    description="Re-queue a failed background repository ingestion job.",
)
async def retry_ingestion_job(
    job_id: str,
    job_manager: BackgroundIngestionManager = Depends(get_background_ingestion_manager),
) -> APIResponse[IngestionJobStatusData]:
    """Re-queue a failed ingestion job."""
    job = await job_manager.retry_job(job_id)
    return APIResponse(
        message="Ingestion job re-queued",
        data=job,
    )

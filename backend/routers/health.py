"""Health-check endpoints.

Split into liveness and readiness because orchestrators use them differently:
a failing liveness probe restarts the container, a failing readiness probe only
removes it from the load balancer.
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from backend.api.deps import HealthServiceDep, SessionDep
from backend.schemas.common import ErrorResponse
from backend.schemas.health import LivenessResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description="Confirms the process is running. Checks no dependencies.",
)
async def liveness(service: HealthServiceDep) -> LivenessResponse:
    """Return process identity and version."""
    return service.liveness()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description="Confirms every dependency needed to serve traffic is reachable.",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "At least one dependency is unavailable.",
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def readiness(
    service: HealthServiceDep,
    session: SessionDep,
    response: Response,
) -> ReadinessResponse:
    """Return the status of each dependency, with 503 when any is down."""
    result = await service.readiness(session)
    if result.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result

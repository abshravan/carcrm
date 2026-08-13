"""Schemas for the health endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CheckStatus = Literal["ok", "error"]


class LivenessResponse(BaseModel):
    """Reported by the liveness probe."""

    status: Literal["ok"] = "ok"
    app: str = Field(description="Application name.")
    version: str = Field(description="Deployed application version.")
    environment: str = Field(description="Environment the process is running in.")


class DependencyCheck(BaseModel):
    """Outcome of a single dependency check."""

    name: str = Field(description="Dependency identifier, e.g. 'database'.")
    status: CheckStatus
    latency_ms: float = Field(ge=0, description="Time the check took, in milliseconds.")
    error: str | None = Field(default=None, description="Failure reason when status is 'error'.")


class ReadinessResponse(BaseModel):
    """Reported by the readiness probe."""

    status: CheckStatus
    checks: list[DependencyCheck]

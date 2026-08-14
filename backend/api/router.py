"""Aggregation point for all v1 routes.

Each milestone adds one ``include_router`` line here. ``main.py`` mounts this
single router under the configured prefix, so the version prefix is never
repeated in individual route modules.
"""

from __future__ import annotations

from fastapi import APIRouter

from backend.routers import auth, customers, health, jobs, kiosk, tracking, vehicles

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(customers.router)
api_router.include_router(vehicles.router)
api_router.include_router(jobs.router)
api_router.include_router(kiosk.router)
api_router.include_router(tracking.router)

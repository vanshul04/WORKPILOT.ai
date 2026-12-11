"""Top-level API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import approvals, audit, auth, dashboard, health, integrations, runs, tools

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(approvals.router)
api_v1_router.include_router(tools.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(integrations.router)

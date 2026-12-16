"""Aggregated API v1 router."""

from fastapi import APIRouter

from app.api.v1.documents import router as documents_router
from app.api.v1.tenants import router as tenants_router
from app.api.v1.usage import router as usage_router
from app.api.v1.workflows import router as workflows_router

api_v1_router = APIRouter(prefix="/v1")
api_v1_router.include_router(tenants_router)
api_v1_router.include_router(documents_router)
api_v1_router.include_router(workflows_router)
api_v1_router.include_router(usage_router)

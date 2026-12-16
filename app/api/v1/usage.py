"""Per-tenant token metering and cost summary API router."""

from fastapi import APIRouter, Depends

from app.api.deps import get_current_tenant, get_usage_service
from app.models.tenant import Tenant
from app.schemas.usage import UsageSummaryResponse
from app.services.usage_service import UsageService

router = APIRouter(prefix="/usage", tags=["Usage"])


@router.get(
    "/summary",
    response_model=UsageSummaryResponse,
    summary="Get aggregated token usage and estimated USD cost for the authenticated tenant",
)
async def get_usage_summary(
    current_tenant: Tenant = Depends(get_current_tenant),
    usage_service: UsageService = Depends(get_usage_service),
) -> UsageSummaryResponse:
    """Return tenant-scoped token totals, USD cost, and per-endpoint usage breakdown."""
    return await usage_service.get_summary(tenant_id=current_tenant.id)

"""Service for aggregating tenant-scoped token consumption and cost summaries."""

from typing import Protocol
import uuid

from app.repositories.usage_repo import TenantUsageAggregation
from app.schemas.usage import EndpointUsageSummary, UsageSummaryResponse


class UsageSummaryRepoProtocol(Protocol):
    """Repository contract required by UsageService."""

    async def summarize_by_tenant(self, tenant_id: uuid.UUID) -> TenantUsageAggregation:
        """Aggregate usage metrics strictly scoped to tenant_id."""


class UsageService:
    """Computes structured per-tenant usage and cost summary responses."""

    def __init__(self, usage_repo: UsageSummaryRepoProtocol) -> None:
        self._usage_repo = usage_repo

    async def get_summary(self, *, tenant_id: uuid.UUID) -> UsageSummaryResponse:
        """Return aggregated token counts, USD cost, and per-endpoint breakdown."""
        agg = await self._usage_repo.summarize_by_tenant(tenant_id)

        endpoint_items = [
            EndpointUsageSummary(
                endpoint=item.endpoint,
                requests=item.requests,
                input_tokens=item.input_tokens,
                output_tokens=item.output_tokens,
                total_tokens=item.input_tokens + item.output_tokens,
                estimated_cost_usd=float(item.estimated_cost_usd),
            )
            for item in agg.by_endpoint
        ]

        return UsageSummaryResponse(
            tenant_id=agg.tenant_id,
            total_requests=agg.total_requests,
            total_input_tokens=agg.total_input_tokens,
            total_output_tokens=agg.total_output_tokens,
            total_tokens=agg.total_input_tokens + agg.total_output_tokens,
            total_estimated_cost_usd=float(agg.total_estimated_cost_usd),
            by_endpoint=endpoint_items,
        )

"""Repository for per-tenant token metering persistence and usage aggregation."""

from dataclasses import dataclass
from decimal import Decimal
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.usage import UsageLog


@dataclass(frozen=True)
class EndpointUsageMetrics:
    """Aggregated token and cost metrics for a single API endpoint."""

    endpoint: str
    requests: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: Decimal


@dataclass(frozen=True)
class TenantUsageAggregation:
    """Aggregated usage totals and per-endpoint breakdown for one tenant."""

    tenant_id: uuid.UUID
    total_requests: int
    total_input_tokens: int
    total_output_tokens: int
    total_estimated_cost_usd: Decimal
    by_endpoint: list[EndpointUsageMetrics]


class UsageRepository:
    """Data access operations for the usage_logs table with strict tenant isolation."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        tenant_id: uuid.UUID,
        endpoint: str,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: Decimal,
        latency_ms: int = 0,
    ) -> UsageLog:
        """Record a single token metering entry scoped to tenant_id."""
        usage_log = UsageLog(
            tenant_id=tenant_id,
            endpoint=endpoint,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost_usd,
            latency_ms=latency_ms,
        )
        self._session.add(usage_log)
        await self._session.commit()
        await self._session.refresh(usage_log)
        return usage_log

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> list[UsageLog]:
        """Return usage logs scoped strictly to the given tenant_id."""
        stmt = (
            select(UsageLog)
            .where(UsageLog.tenant_id == tenant_id)
            .order_by(UsageLog.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def summarize_by_tenant(self, tenant_id: uuid.UUID) -> TenantUsageAggregation:
        """Aggregate request counts, token totals, and USD costs strictly for tenant_id."""
        stmt = (
            select(
                UsageLog.endpoint,
                func.count(UsageLog.id).label("request_count"),
                func.coalesce(func.sum(UsageLog.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(UsageLog.output_tokens), 0).label("output_tokens"),
                func.coalesce(
                    func.sum(UsageLog.estimated_cost_usd),
                    Decimal("0.000000"),
                ).label("estimated_cost_usd"),
            )
            .where(UsageLog.tenant_id == tenant_id)
            .group_by(UsageLog.endpoint)
            .order_by(UsageLog.endpoint.asc())
        )
        result = await self._session.execute(stmt)
        rows = result.all()

        by_endpoint: list[EndpointUsageMetrics] = []
        total_requests = 0
        total_input_tokens = 0
        total_output_tokens = 0
        total_cost = Decimal("0.000000")

        for row in rows:
            req_count = int(row.request_count)
            in_tok = int(row.input_tokens)
            out_tok = int(row.output_tokens)
            cost = Decimal(str(row.estimated_cost_usd))

            total_requests += req_count
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            total_cost += cost

            by_endpoint.append(
                EndpointUsageMetrics(
                    endpoint=str(row.endpoint),
                    requests=req_count,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    estimated_cost_usd=cost,
                )
            )

        return TenantUsageAggregation(
            tenant_id=tenant_id,
            total_requests=total_requests,
            total_input_tokens=total_input_tokens,
            total_output_tokens=total_output_tokens,
            total_estimated_cost_usd=total_cost,
            by_endpoint=by_endpoint,
        )

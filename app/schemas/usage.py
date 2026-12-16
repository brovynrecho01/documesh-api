"""Pydantic schemas for per-tenant token metering and cost summary endpoints."""

import uuid

from pydantic import BaseModel, Field


class EndpointUsageSummary(BaseModel):
    """Token consumption and cost metrics grouped by API endpoint."""

    endpoint: str = Field(..., examples=["/v1/workflows/run"])
    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float


class UsageSummaryResponse(BaseModel):
    """Tenant-scoped metering summary returned by GET /v1/usage/summary."""

    tenant_id: uuid.UUID
    total_requests: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    total_estimated_cost_usd: float
    by_endpoint: list[EndpointUsageSummary]

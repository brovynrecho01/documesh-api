"""Tenant provisioning API router."""

from fastapi import APIRouter, Depends, status

from app.api.deps import get_tenant_service, require_admin_secret
from app.schemas.tenant import TenantCreateRequest, TenantCreateResponse
from app.services.tenant_service import TenantService

router = APIRouter(prefix="/tenants", tags=["Tenants"])


@router.post(
    "",
    response_model=TenantCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new tenant and issue an API key",
    dependencies=[Depends(require_admin_secret)],
)
async def create_tenant(
    payload: TenantCreateRequest,
    tenant_service: TenantService = Depends(get_tenant_service),
) -> TenantCreateResponse:
    """Provision a tenant and return its one-time plaintext dm_live_ API key."""
    tenant, plaintext_key = await tenant_service.create_tenant(name=payload.name)
    return TenantCreateResponse(
        tenant_id=tenant.id,
        name=tenant.name,
        api_key=plaintext_key,
    )

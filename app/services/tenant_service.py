"""Tenant provisioning and X-API-Key authentication service."""

from typing import Protocol

from fastapi import status

from app.core.exceptions import AppError
from app.core.security import generate_api_key, hash_api_key, verify_api_key
from app.models.tenant import Tenant


class TenantRepoProtocol(Protocol):
    """Repository contract required by TenantService."""

    async def create(self, *, name: str, api_key_hash: str) -> Tenant:
        """Persist a new tenant record."""

    async def get_by_api_key_hash(self, api_key_hash: str) -> Tenant | None:
        """Look up a tenant by hashed API key."""


class TenantService:
    """Handles tenant creation and API key authentication."""

    def __init__(self, tenant_repo: TenantRepoProtocol) -> None:
        self._tenant_repo = tenant_repo

    async def create_tenant(self, *, name: str) -> tuple[Tenant, str]:
        """Provision a new tenant and return (tenant, plaintext_api_key)."""
        plaintext_key = generate_api_key()
        key_hash = hash_api_key(plaintext_key)
        tenant = await self._tenant_repo.create(
            name=name,
            api_key_hash=key_hash,
        )
        return tenant, plaintext_key

    async def authenticate_api_key(self, raw_api_key: str | None) -> Tenant:
        """Resolve and validate an active tenant from an X-API-Key header value."""
        if not raw_api_key or not raw_api_key.strip():
            raise AppError(
                code="INVALID_API_KEY",
                message="The provided X-API-Key is missing or invalid.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        candidate_key = raw_api_key.strip()
        key_hash = hash_api_key(candidate_key)
        tenant = await self._tenant_repo.get_by_api_key_hash(key_hash)

        if (
            tenant is None
            or not tenant.is_active
            or not verify_api_key(candidate_key, tenant.api_key_hash)
        ):
            raise AppError(
                code="INVALID_API_KEY",
                message="The provided X-API-Key is missing or invalid.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        return tenant

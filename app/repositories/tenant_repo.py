"""Repository for Tenant persistence and API key hash lookup."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import Tenant


class TenantRepository:
    """Data access operations for the tenants table."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, *, name: str, api_key_hash: str) -> Tenant:
        """Persist a new active tenant with a hashed API key."""
        tenant = Tenant(
            name=name,
            api_key_hash=api_key_hash,
            is_active=True,
        )
        self._session.add(tenant)
        await self._session.commit()
        await self._session.refresh(tenant)
        return tenant

    async def get_by_api_key_hash(self, api_key_hash: str) -> Tenant | None:
        """Fetch a tenant matching the given SHA-256 API key hash."""
        stmt = select(Tenant).where(Tenant.api_key_hash == api_key_hash)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, tenant_id: uuid.UUID) -> Tenant | None:
        """Fetch a tenant by its primary UUID."""
        stmt = select(Tenant).where(Tenant.id == tenant_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

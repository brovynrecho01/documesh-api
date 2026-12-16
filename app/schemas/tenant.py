"""Pydantic schemas for tenant provisioning endpoints."""

import uuid

from pydantic import BaseModel, Field, field_validator


class TenantCreateRequest(BaseModel):
    """Payload to create a new tenant and issue an initial API key."""

    name: str = Field(..., min_length=1, max_length=120, examples=["Acme Legal Corp"])

    @field_validator("name")
    @classmethod
    def strip_and_validate_name(cls, value: str) -> str:
        """Trim surrounding whitespace and reject blank tenant names."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Tenant name must not be blank.")
        return cleaned


class TenantCreateResponse(BaseModel):
    """Response returned once upon tenant creation with the plaintext API key."""

    tenant_id: uuid.UUID
    name: str
    api_key: str = Field(..., examples=["dm_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c"])
    warning: str = Field(
        default="Store this API key securely. It will not be shown again.",
    )

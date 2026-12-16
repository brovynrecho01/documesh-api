"""Standardized API error response schemas."""

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error body returned on all error responses."""

    code: str = Field(..., examples=["INVALID_API_KEY"])
    message: str = Field(
        ...,
        examples=["The provided X-API-Key is missing or invalid."],
    )


class ErrorResponse(BaseModel):
    """Top-level envelope for all DocuMesh API error responses."""

    error: ErrorDetail

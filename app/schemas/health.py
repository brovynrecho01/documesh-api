"""Health check and root landing response schemas."""

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Contract returned by GET /health."""

    status: Literal["ok"] = Field(default="ok")
    service: str = Field(..., examples=["documesh-api"])
    version: str = Field(..., examples=["1.0.0"])
    env: Literal["development", "test", "production"] = Field(..., examples=["development"])
    llm_provider: Literal["gemini", "mock"] = Field(..., examples=["mock"])


class RootInfoResponse(BaseModel):
    """Informative landing response returned by GET / for live demos."""

    name: str = Field(..., examples=["DocuMesh API"])
    version: str = Field(..., examples=["1.0.0"])
    status: Literal["ok"] = Field(default="ok")
    docs_url: str = Field(default="/docs")
    redoc_url: str = Field(default="/redoc")
    health_url: str = Field(default="/health")
    architecture: str = Field(
        default="Multi-Agent RAG (Retriever -> Analyst -> Verifier)",
    )

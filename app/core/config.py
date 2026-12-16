"""Application settings loaded via pydantic-settings with strict typing."""

from functools import lru_cache
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for DocuMesh API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="documesh-api")
    app_version: str = Field(default="1.0.0")
    app_env: Literal["development", "test", "production"] = Field(default="development")

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/documesh",
    )

    gemini_api_key: str = Field(default="")
    gemini_chat_model: str = Field(default="gemini-2.5-flash")
    gemini_embedding_model: str = Field(default="gemini-embedding-001")
    llm_provider: Literal["gemini", "mock"] = Field(default="mock")
    embedding_dim: int = Field(default=768, ge=1)

    admin_secret: str = Field(default="")
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    @property
    def is_production(self) -> bool:
        """Return True when running in production (e.g. Vercel Serverless)."""
        return self.app_env == "production"

    @property
    def async_database_url(self) -> str:
        """Normalize Postgres URLs for SQLAlchemy + asyncpg compatibility."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]

        parts = urlsplit(url)
        filtered_query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in {"sslmode", "channel_binding"}
        ]
        return urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path,
                urlencode(filtered_query),
                parts.fragment,
            )
        )

    def get_asyncpg_connect_args(self) -> dict[str, Any]:
        """Extract asyncpg-compatible SSL arguments from libpq-style query params."""
        parts = urlsplit(self.database_url.strip())
        query_params = {
            key.lower(): value.lower()
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
        }
        sslmode = query_params.get("sslmode")
        if sslmode in {"require", "verify-ca", "verify-full"}:
            return {"ssl": "require"}
        return {}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()

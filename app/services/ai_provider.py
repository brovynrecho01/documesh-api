"""AI provider abstraction supporting Google Gemini (google-genai) and deterministic mock mode."""

from abc import ABC, abstractmethod
import hashlib
import math
import re

from fastapi import status
from google import genai
from google.genai import types

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError

_TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9]+")


def estimate_token_count(text: str) -> int:
    """Estimate token count conservatively when provider metadata is unavailable."""
    stripped = text.strip()
    if not stripped:
        return 0
    word_estimate = len(stripped.split())
    char_estimate = max(1, len(stripped) // 4)
    return max(word_estimate, char_estimate)


class AIProvider(ABC):
    """Abstract async interface for embedding and text generation providers."""

    @property
    @abstractmethod
    def chat_model_name(self) -> str:
        """Return the identifier of the active chat/text generation model."""

    @property
    @abstractmethod
    def embedding_model_name(self) -> str:
        """Return the identifier of the active embedding model."""

    @abstractmethod
    async def embed_texts(self, texts: list[str]) -> tuple[list[list[float]], int]:
        """Embed a batch of texts into fixed-dimension vectors and return (vectors, input_tokens)."""

    @abstractmethod
    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, int, int]:
        """Generate text from prompts and return (response_text, input_tokens, output_tokens)."""


class GeminiAIProvider(AIProvider):
    """Production AI provider backed by the official google-genai Python SDK."""

    def __init__(
        self,
        *,
        api_key: str,
        chat_model: str = "gemini-2.5-flash",
        embedding_model: str = "gemini-embedding-001",
        embedding_dim: int = 768,
    ) -> None:
        if not api_key.strip():
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message="GEMINI_API_KEY is required when LLM_PROVIDER is set to 'gemini'.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            )
        self._chat_model = chat_model
        self._embedding_model = embedding_model
        self._embedding_dim = embedding_dim
        self._client = genai.Client(api_key=api_key)

    @property
    def chat_model_name(self) -> str:
        """Return the configured Gemini chat model name."""
        return self._chat_model

    @property
    def embedding_model_name(self) -> str:
        """Return the configured Gemini embedding model name."""
        return self._embedding_model

    async def embed_texts(self, texts: list[str]) -> tuple[list[list[float]], int]:
        """Generate 768-dimensional embeddings via google-genai async client."""
        if not texts:
            return [], 0

        try:
            response = await self._client.aio.models.embed_content(
                model=self._embedding_model,
                contents=texts,
                config=types.EmbedContentConfig(
                    output_dimensionality=self._embedding_dim,
                ),
            )
        except Exception as exc:
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message=f"Gemini embedding request failed: {exc}",
                status_code=status.HTTP_502_BAD_GATEWAY,
            ) from exc

        embeddings_items = response.embeddings or []
        if len(embeddings_items) != len(texts):
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message="Gemini embedding response count did not match input texts.",
                status_code=status.HTTP_502_BAD_GATEWAY,
            )

        vectors: list[list[float]] = []
        reported_tokens = 0
        for item in embeddings_items:
            values = list(item.values or [])
            if len(values) != self._embedding_dim:
                raise AppError(
                    code="LLM_PROVIDER_ERROR",
                    message=(
                        f"Expected {self._embedding_dim}-dim embedding vector, "
                        f"received {len(values)}."
                    ),
                    status_code=status.HTTP_502_BAD_GATEWAY,
                )
            vectors.append([float(val) for val in values])
            if item.statistics is not None and item.statistics.token_count is not None:
                reported_tokens += int(item.statistics.token_count)

        total_input_tokens = (
            reported_tokens
            if reported_tokens > 0
            else sum(estimate_token_count(text) for text in texts)
        )
        return vectors, total_input_tokens

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, int, int]:
        """Generate text via google-genai async client with system instructions."""
        try:
            response = await self._client.aio.models.generate_content(
                model=self._chat_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                ),
            )
        except Exception as exc:
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message=f"Gemini text generation failed: {exc}",
                status_code=status.HTTP_502_BAD_GATEWAY,
            ) from exc

        output_text = (response.text or "").strip()
        usage = response.usage_metadata
        input_tokens = (
            int(usage.prompt_token_count)
            if usage is not None and usage.prompt_token_count is not None
            else estimate_token_count(system_prompt) + estimate_token_count(user_prompt)
        )
        output_tokens = (
            int(usage.candidates_token_count)
            if usage is not None and usage.candidates_token_count is not None
            else estimate_token_count(output_text)
        )
        return output_text, input_tokens, output_tokens


class MockAIProvider(AIProvider):
    """Deterministic local AI provider for fast, zero-quota automated tests."""

    def __init__(self, *, embedding_dim: int = 768) -> None:
        self._embedding_dim = embedding_dim

    @property
    def chat_model_name(self) -> str:
        """Return the mock chat model identifier."""
        return "mock-gemini-2.5-flash"

    @property
    def embedding_model_name(self) -> str:
        """Return the mock embedding model identifier."""
        return "mock-gemini-embedding-001"

    def _embed_single(self, text: str) -> list[float]:
        """Generate a deterministic L2-normalized vector of length embedding_dim."""
        vector = [0.0] * self._embedding_dim
        tokens = _TOKEN_PATTERN.findall(text.lower())

        if tokens:
            for token in tokens:
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                for offset in range(0, 16, 4):
                    bucket = int.from_bytes(digest[offset : offset + 2], "big") % self._embedding_dim
                    sign = 1.0 if (digest[offset + 2] & 1) == 0 else -1.0
                    weight = 0.5 + (digest[offset + 3] / 255.0)
                    vector[bucket] += sign * weight
        else:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            for idx in range(self._embedding_dim):
                byte_val = digest[idx % len(digest)]
                vector[idx] = (byte_val / 127.5) - 1.0

        norm = math.sqrt(sum(val * val for val in vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return [round(val / norm, 6) for val in vector]

    async def embed_texts(self, texts: list[str]) -> tuple[list[list[float]], int]:
        """Deterministically embed a list of texts into normalized 768-dim vectors."""
        if not texts:
            return [], 0
        vectors = [self._embed_single(text) for text in texts]
        total_input_tokens = sum(max(1, estimate_token_count(text)) for text in texts)
        return vectors, total_input_tokens

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, int, int]:
        """Return a deterministic structured response without external network calls."""
        citation_tags = re.findall(r"\[Doc: [^\]]+, Chunk #\d+\]", user_prompt)
        condensed = " ".join(user_prompt.strip().split())
        snippet = condensed[:220]

        if citation_tags:
            unique_tags = list(dict.fromkeys(citation_tags))[:3]
            citations_str = " ".join(unique_tags)
            response_text = (
                f"[MOCK RESPONSE] Verified answer grounded in retrieved documents: "
                f"{snippet} {citations_str}"
            )
        else:
            response_text = f"[MOCK RESPONSE] Based on provided context: {snippet}"

        input_tokens = max(
            1,
            estimate_token_count(system_prompt) + estimate_token_count(user_prompt),
        )
        output_tokens = max(1, estimate_token_count(response_text))
        return response_text, input_tokens, output_tokens


def get_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Instantiate the configured AIProvider implementation (gemini or mock)."""
    resolved = settings or get_settings()
    if resolved.llm_provider == "gemini":
        return GeminiAIProvider(
            api_key=resolved.gemini_api_key,
            chat_model=resolved.gemini_chat_model,
            embedding_model=resolved.gemini_embedding_model,
            embedding_dim=resolved.embedding_dim,
        )
    return MockAIProvider(embedding_dim=resolved.embedding_dim)

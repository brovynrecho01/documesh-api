"""Centralized token pricing constants and USD cost estimation utilities."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

_ONE_MILLION = Decimal("1000000")
_USD_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class ModelPricing:
    """Per-million-token pricing rates in USD for a specific model."""

    input_per_million_usd: Decimal
    output_per_million_usd: Decimal


MODEL_PRICING: dict[str, ModelPricing] = {
    "gemini-2.5-flash": ModelPricing(
        input_per_million_usd=Decimal("0.15"),
        output_per_million_usd=Decimal("0.60"),
    ),
    "gemini-embedding-001": ModelPricing(
        input_per_million_usd=Decimal("0.15"),
        output_per_million_usd=Decimal("0.00"),
    ),
    "mock-gemini-2.5-flash": ModelPricing(
        input_per_million_usd=Decimal("0.15"),
        output_per_million_usd=Decimal("0.60"),
    ),
    "mock-gemini-embedding-001": ModelPricing(
        input_per_million_usd=Decimal("0.15"),
        output_per_million_usd=Decimal("0.00"),
    ),
}

DEFAULT_MODEL_PRICING = ModelPricing(
    input_per_million_usd=Decimal("0.15"),
    output_per_million_usd=Decimal("0.60"),
)


def calculate_estimated_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int = 0,
) -> Decimal:
    """Calculate quantized USD cost (6 decimal places) for a model invocation."""
    if input_tokens <= 0 and output_tokens <= 0:
        return Decimal("0.000000")

    pricing = MODEL_PRICING.get(model_name, DEFAULT_MODEL_PRICING)
    input_cost = (Decimal(max(0, input_tokens)) * pricing.input_per_million_usd) / _ONE_MILLION
    output_cost = (Decimal(max(0, output_tokens)) * pricing.output_per_million_usd) / _ONE_MILLION
    return (input_cost + output_cost).quantize(_USD_QUANTUM, rounding=ROUND_HALF_UP)

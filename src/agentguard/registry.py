"""The approved model pool and the capabilities exposed by the core."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .domain import Contract, ProviderName, Usage


class Model(Contract):
    id: str
    provider: ProviderName
    role: Literal["primary", "escalation", "experimental", "local_baseline"]
    supports_tools: bool = True
    supports_json_schema: bool = True
    tool_reliability: Literal["candidate", "experimental"] = "candidate"
    context_tokens: int


class ModelStatus(Contract):
    model: Model
    availability: Literal["available", "unavailable", "disabled", "unknown"]


@dataclass(frozen=True, slots=True)
class ModelSpec:
    model: Model
    input_usd_per_million: Decimal | None = None
    output_usd_per_million: Decimal | None = None

    def estimate_usd(self, usage: Usage | None) -> Decimal | None:
        if (usage is None or usage.input_tokens is None or usage.output_tokens is None
                or self.input_usd_per_million is None or self.output_usd_per_million is None):
            return None
        return (usage.input_tokens * self.input_usd_per_million
                + usage.output_tokens * self.output_usd_per_million) / Decimal(1_000_000)


GROQ_20B = "openai/gpt-oss-20b"
GROQ_120B = "openai/gpt-oss-120b"
GROQ_QWEN = "qwen/qwen3.8-27b"
OLLAMA_LLAMA = "llama3.2:1b"

# Public list prices, in USD per million tokens, reviewed 2026-12-08.
POOL = {
    GROQ_20B: ModelSpec(Model(id=GROQ_20B, provider=ProviderName.GROQ, role="primary", context_tokens=131_072),
                        Decimal("0.17"), Decimal("0.36")),
    GROQ_120B: ModelSpec(Model(id=GROQ_120B, provider=ProviderName.GROQ, role="escalation", context_tokens=131_072),
                         Decimal("0.33"), Decimal("0.71")),
    GROQ_QWEN: ModelSpec(Model(id=GROQ_QWEN, provider=ProviderName.GROQ, role="experimental",
                               tool_reliability="experimental", context_tokens=131_072),
                         Decimal("0.80"), Decimal("4.00")),
    OLLAMA_LLAMA: ModelSpec(Model(id=OLLAMA_LLAMA, provider=ProviderName.OLLAMA, role="local_baseline",
                                  tool_reliability="experimental", context_tokens=4096)),
}

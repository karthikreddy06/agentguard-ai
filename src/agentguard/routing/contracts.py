"""Request, budget, decision, and sanitized telemetry contracts."""

from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field

from ..domain import Completion, Contract, InferenceRequest, Quota, Usage
from ..evaluation.failures import Category, Issue
from ..evaluation.validators import RuntimePolicy


class Policy(StrEnum):
    LOCAL = "always-local"
    GPT20 = "always-gpt-oss-20b"
    GPT120 = "always-gpt-oss-120b"
    QWEN = "always-qwen"
    RETRY = "same-model-retry"
    FIXED = "fixed-order-fallback"
    ADAPTIVE = "failure-aware-adaptive"


class Action(StrEnum):
    INITIAL = "initial"
    RETRY = "same-model-retry"
    REPAIR = "same-model-repair"
    SCHEMA = "schema-constrained-regeneration"
    SWITCH = "compatible-model-switch"
    FAILOVER = "provider-fallback"
    LOCAL = "safe-local-fallback"
    STOP = "terminate"


class Limits(Contract):
    attempts: int = Field(default=4, ge=1, le=16)
    input_tokens: int = Field(default=12_000, ge=1, le=200_000)
    output_tokens: int = Field(default=512, ge=1, le=8192)
    wall_ms: int = Field(default=30_000, ge=50, le=120_000)
    workflow_steps: int = Field(default=2, ge=1, le=8)
    recoveries_per_step: int = Field(default=1, ge=0, le=1)


class Remaining(Contract):
    attempts: int
    input_reservation_tokens: int
    output_reservation_tokens: int
    wall_ms: float
    workflow_steps: int
    recovery_attempts_this_step: int


class AdaptiveRequest(Contract):
    request: InferenceRequest
    policy: Policy = Field(default=Policy.ADAPTIVE, strict=False)
    budget: Limits = Limits()
    constraints: RuntimePolicy = RuntimePolicy()
    initial_schema_mode: Literal["native", "prompt"] = "native"


class Features(Contract):
    task_type: Literal["tool_workflow", "tool_request", "abstention", "extraction", "text"]
    output_format: Literal["text", "json", "native_tools"]
    needs_tools: bool
    tool_count: int
    schema_nodes: int
    schema_depth: int
    input_bytes: int
    explicit_constraints: int
    remaining: Remaining


class Decision(Contract):
    step: int
    reason: str
    selected_model: str | None
    eligible_models: list[str]
    rejected: dict[str, str]
    features: Features
    failure: Category | None = None
    action: Action
    overhead_ms: float
    outcome: Literal["success", "error", "not_dispatched"]


class Attempt(Contract):
    step: int
    model: str
    action: Action
    trace_id: UUID | None = None
    failure: Issue | None = None
    usage: Usage | None = None
    quota: Quota | None = None
    provider_called: bool | None
    synthetic: bool = False
    input_reserved: int
    output_reserved: int
    elapsed_ms: float
    actual_spend_inr: Decimal = Decimal(0)
    estimated_equivalent_usd: Decimal | None = None


class RoutingResult(Contract):
    id: UUID
    policy: Policy
    status: Literal["success", "error"]
    response: Completion | None = Field(default=None, repr=False)
    failure: Issue | None = None
    decisions: list[Decision]
    attempts: list[Attempt]
    output_latency_ms: float
    remaining: Remaining

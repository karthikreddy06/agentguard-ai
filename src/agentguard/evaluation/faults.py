"""Deterministic faults applied at a single eligible step per selected case."""

from hashlib import sha256
from enum import StrEnum

from pydantic import Field

from ..domain import Completion, Contract, Tool, ToolCall
from .failures import Category


class FaultKind(StrEnum):
    INVALID_JSON = "invalid_json"
    INVALID_TOOL = "invalid_tool"
    MISSING_ARGUMENT = "missing_argument"
    MALFORMED_ARGUMENT = "malformed_argument"
    TOOL_ERROR = "tool_execution_error"
    TIMEOUT = "provider_timeout"
    HTTP_429 = "http_429"
    OUTAGE = "provider_outage"


class FaultPlan(Contract):
    kind: FaultKind = Field(strict=False)
    seed: int = Field(default=7, ge=0, le=2**31 - 1)
    percent: int = Field(default=100, ge=1, le=100)

    def selects(self, case_id: str) -> bool:
        token = sha256(f"{self.seed}:{self.kind}:{case_id}".encode()).digest()
        return int.from_bytes(token[:8], "big") % 100 < self.percent


PROVIDER_FAULTS = {
    FaultKind.TIMEOUT: (Category.PROVIDER_TIMEOUT, None),
    FaultKind.HTTP_429: (Category.RATE_LIMIT, 429),
    FaultKind.OUTAGE: (Category.PROVIDER_UNAVAILABLE, 503),
}


def substitute(kind: FaultKind, tools: list[Tool]) -> Completion:
    if kind == FaultKind.INVALID_JSON:
        return Completion(content='{"bad":')
    if kind == FaultKind.INVALID_TOOL:
        return Completion(tool_calls=[ToolCall(name="unregistered_simulated_tool", arguments={})])
    tool = tools[0]
    args = {} if kind == FaultKind.MISSING_ARGUMENT else {name: {} for name in tool.parameters.required or []}
    return Completion(tool_calls=[ToolCall(name=tool.name, arguments=args)])

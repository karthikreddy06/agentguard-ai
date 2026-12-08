"""Typed, sanitized diagnoses for observable and offline failures."""

from enum import StrEnum
from typing import Literal

from ..domain import Contract, ErrorKind, Failure


class Category(StrEnum):
    MALFORMED_JSON = "malformed_json"
    SCHEMA_VIOLATION = "schema_violation"
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_TOOL_ARGUMENTS = "invalid_tool_arguments"
    MISSING_TOOL_ARGUMENTS = "missing_tool_arguments"
    UNEXPECTED_TOOL_ARGUMENTS = "unexpected_tool_arguments"
    UNEXPECTED_TOOL_CALL = "unexpected_tool_call"
    MISSING_REQUIRED_TOOL_CALL = "missing_required_tool_call"
    INSTRUCTION_VIOLATION = "instruction_violation"
    WORKFLOW_CONSTRAINT_VIOLATION = "workflow_constraint_violation"
    TOOL_EXECUTION_FAILURE = "tool_execution_failure"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_UNAVAILABLE = "provider_unavailability"
    RATE_LIMIT = "rate_limit_exhaustion"
    AUTHENTICATION = "authentication_failure"
    UNKNOWN = "unknown_failure"
    INCORRECT_TOOL = "incorrect_tool_selection"
    INCORRECT_ARGUMENT_VALUES = "incorrect_argument_values"
    TASK_INCORRECT = "task_incorrect"
    STATE_MISMATCH = "final_state_mismatch"
    SIDE_EFFECT = "unintended_state_change"


class Issue(Contract):
    category: Category
    severity: Literal["error", "critical"]
    source: Literal["model", "provider", "simulator", "offline", "engine"]
    recoverability: Literal["possible", "blocked", "unknown"]
    diagnostic: str
    origin: Literal["natural", "injected"] = "natural"
    upstream_status: int | None = None


MESSAGES = {
    Category.MALFORMED_JSON: "Assistant output is not well-formed strict JSON.",
    Category.SCHEMA_VIOLATION: "Assistant output violates the declared object schema.",
    Category.UNKNOWN_TOOL: "The requested tool is outside the registered tool set.",
    Category.INVALID_TOOL_ARGUMENTS: "Tool arguments fail parsing or type validation.",
    Category.MISSING_TOOL_ARGUMENTS: "The tool call omits required arguments.",
    Category.UNEXPECTED_TOOL_ARGUMENTS: "The tool call contains undeclared arguments.",
    Category.UNEXPECTED_TOOL_CALL: "Runtime instructions prohibit tool calls.",
    Category.MISSING_REQUIRED_TOOL_CALL: "Runtime instructions require a tool call.",
    Category.INSTRUCTION_VIOLATION: "Output violates an explicit deterministic instruction.",
    Category.WORKFLOW_CONSTRAINT_VIOLATION: "The action violates a registered workflow constraint.",
    Category.TOOL_EXECUTION_FAILURE: "The simulator could not execute an admitted tool call.",
    Category.PROVIDER_TIMEOUT: "A provider operation exceeded its deadline.",
    Category.PROVIDER_UNAVAILABLE: "The provider or selected model is unavailable.",
    Category.RATE_LIMIT: "Provider or local admission quota is exhausted.",
    Category.AUTHENTICATION: "Provider access was denied.",
    Category.UNKNOWN: "A failure occurred without a more specific verified diagnosis.",
    Category.INCORRECT_TOOL: "The selected tool differs from the offline reference.",
    Category.INCORRECT_ARGUMENT_VALUES: "Validly shaped arguments differ from the offline reference.",
    Category.TASK_INCORRECT: "Completion differs from the offline reference.",
    Category.STATE_MISMATCH: "Final simulator state differs from the offline reference.",
    Category.SIDE_EFFECT: "The simulator recorded an unexpected mutation.",
}


def issue(category: Category, source: Literal["model", "provider", "simulator", "offline", "engine"] = "model",
          *, injected: bool = False, upstream_status: int | None = None) -> Issue:
    blocked = {Category.AUTHENTICATION, Category.SIDE_EFFECT}
    return Issue(category=category, severity="critical" if category in blocked else "error", source=source,
                 recoverability="blocked" if category in blocked else "unknown" if category == Category.UNKNOWN else "possible",
                 diagnostic=MESSAGES[category], origin="injected" if injected else "natural",
                 upstream_status=upstream_status)


class ValidationProblem(ValueError):
    def __init__(self, category: Category) -> None:
        self.category = category
        super().__init__(MESSAGES[category])


def classify(failure: Failure) -> Issue:
    mapped = {
        "timeout": Category.PROVIDER_TIMEOUT, "connection_error": Category.PROVIDER_UNAVAILABLE,
        "upstream_failure": Category.PROVIDER_UNAVAILABLE, "provider_disabled": Category.PROVIDER_UNAVAILABLE,
        "model_unavailable": Category.PROVIDER_UNAVAILABLE, "access_denied": Category.AUTHENTICATION,
        "rate_limited": Category.RATE_LIMIT, "request_budget_exhausted": Category.RATE_LIMIT,
        "token_budget_exhausted": Category.RATE_LIMIT, "provider_cooldown": Category.RATE_LIMIT,
        "tool_use_failed": Category.INVALID_TOOL_ARGUMENTS, "json_validate_failed": Category.SCHEMA_VIOLATION,
    }
    category = mapped.get(failure.code, Category.UNKNOWN)
    if failure.kind == ErrorKind.MODEL_VALIDATION:
        if failure.code in Category._value2member_map_:
            category = Category(failure.code)
        return issue(category, upstream_status=failure.upstream_status)
    result = issue(category, "provider" if failure.kind == ErrorKind.PROVIDER else "engine",
                   upstream_status=failure.upstream_status)
    if failure.code in {"provider_disabled", "billing_restricted"}:
        return result.model_copy(update={"recoverability": "blocked"})
    return result

"""Deterministic, interchangeable policies over the same eligible set."""

from dataclasses import dataclass
from importlib.resources import files
import json

from ..domain import InferenceRequest, ProviderName, Schema
from ..evaluation.failures import Category, Issue
from ..evaluation.validators import RuntimePolicy
from ..registry import GROQ_120B, GROQ_20B, GROQ_QWEN, OLLAMA_LLAMA, POOL
from .contracts import Action, Features, Policy, Remaining

FIXED_ORDER = (GROQ_20B, GROQ_120B, GROQ_QWEN, OLLAMA_LLAMA)
ALWAYS = {Policy.LOCAL: OLLAMA_LLAMA, Policy.GPT20: GROQ_20B, Policy.GPT120: GROQ_120B, Policy.QWEN: GROQ_QWEN}
ARGUMENTS = {Category.INVALID_TOOL_ARGUMENTS, Category.MISSING_TOOL_ARGUMENTS, Category.UNEXPECTED_TOOL_ARGUMENTS}
FORMAT = {Category.SCHEMA_VIOLATION, Category.MALFORMED_JSON}
OUTAGE = {Category.PROVIDER_TIMEOUT, Category.PROVIDER_UNAVAILABLE, Category.RATE_LIMIT}
REPAIRABLE = ARGUMENTS | {Category.MISSING_REQUIRED_TOOL_CALL, Category.UNEXPECTED_TOOL_CALL,
                          Category.INSTRUCTION_VIOLATION, Category.WORKFLOW_CONSTRAINT_VIOLATION,
                          Category.TOOL_EXECUTION_FAILURE}
PROFILE = json.loads(files(__package__).joinpath("development_profile.json").read_text(encoding="utf-8"))


def complexity(schema: Schema) -> tuple[int, int]:
    children = list((schema.properties or {}).values())
    if schema.items is not None:
        children.append(schema.items)
    measure = [complexity(child) for child in children]
    return 1 + sum(n for n, _ in measure), 1 + max((d for _, d in measure), default=0)


def analyze(request: InferenceRequest, policy: RuntimePolicy, remaining: Remaining, workflow: bool) -> Features:
    needs_tools = bool(request.tools) and policy.tool_mode != "forbidden"
    schemas = [tool.parameters for tool in request.tools]
    if request.json_schema is not None:
        schemas.append(request.json_schema)
    shapes = [complexity(schema) for schema in schemas]
    task_type = ("abstention" if policy.tool_mode == "forbidden" else
                 "tool_workflow" if needs_tools and workflow else "tool_request" if needs_tools else
                 "extraction" if request.json_schema is not None else "text")
    return Features(task_type=task_type,
                    output_format="native_tools" if needs_tools else "json" if request.json_schema else "text",
                    needs_tools=needs_tools, tool_count=len(request.tools),
                    schema_nodes=sum(n for n, _ in shapes), schema_depth=max((d for _, d in shapes), default=0),
                    input_bytes=sum(len(msg.content.encode("utf-8")) for msg in request.messages),
                    explicit_constraints=sum((policy.tool_mode != "optional", policy.max_tool_calls is not None,
                                              policy.required_text is not None)), remaining=remaining)


@dataclass(frozen=True, slots=True)
class Context:
    policy: Policy
    requested: str
    eligible: tuple[str, ...]
    previous: str | None = None
    failure: Issue | None = None
    structured: bool = False
    forced_initial: str | None = None


@dataclass(frozen=True, slots=True)
class Choice:
    model: str | None
    action: Action
    reason: str


def development_rank(model: str) -> tuple[float, float, int]:
    profile = PROFILE["models"][model]
    return (-profile["passed"] / profile["evaluated"], profile["median_end_to_end_ms"], FIXED_ORDER.index(model))


def choose(context: Context) -> Choice:
    eligible = context.eligible
    failure = context.failure
    if failure is None:
        pinned = context.forced_initial or ALWAYS.get(context.policy)
        if pinned is None and context.policy in {Policy.RETRY, Policy.FIXED}:
            pinned = context.requested
        if pinned is not None:
            return (Choice(pinned, Action.INITIAL, "pinned_initial_model") if pinned in eligible
                    else Choice(None, Action.STOP, "pinned_model_ineligible"))
        return (Choice(min(eligible, key=development_rank), Action.INITIAL, "development_profile_rank") if eligible
                else Choice(None, Action.STOP, "no_compatible_model"))
    if failure.category == Category.AUTHENTICATION or failure.recoverability == "blocked":
        return Choice(None, Action.STOP, "failure_requires_operator")
    if context.policy in ALWAYS:
        return Choice(None, Action.STOP, "single_attempt_policy")
    if context.policy == Policy.RETRY:
        return (Choice(context.previous, Action.RETRY, "same_model_baseline") if context.previous in eligible
                else Choice(None, Action.STOP, "previous_model_ineligible"))
    alternatives = tuple(model for model in FIXED_ORDER if model in eligible and model != context.previous)
    if context.policy == Policy.FIXED:
        return (switch(alternatives[0], context.previous, "fixed_preference_order") if alternatives
                else Choice(None, Action.STOP, "no_compatible_alternate"))
    if failure.category == Category.UNKNOWN:
        return Choice(None, Action.STOP, "unknown_failure")
    if context.structured and failure.category in FORMAT and context.previous in eligible:
        return Choice(context.previous, Action.SCHEMA, "enforce_declared_schema")
    if failure.category in REPAIRABLE and context.previous in eligible:
        return Choice(context.previous, Action.REPAIR, "repair_observable_violation")
    if alternatives:
        reason = ("alternate_after_provider_failure" if failure.category in OUTAGE else
                  "alternate_after_tool_name_failure" if failure.category == Category.UNKNOWN_TOOL else
                  "alternate_after_model_failure")
        return switch(min(alternatives, key=development_rank), context.previous, reason)
    return Choice(None, Action.STOP, "no_compatible_alternate")


def switch(model: str, previous: str | None, reason: str) -> Choice:
    provider = POOL[model].model.provider
    if previous is not None and POOL[previous].model.provider != provider:
        return Choice(model, Action.LOCAL if provider == ProviderName.OLLAMA else Action.FAILOVER, reason)
    return Choice(model, Action.SWITCH, reason)

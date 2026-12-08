"""Offline-only comparison of observed execution with pinned reference answers."""

from collections import Counter
from decimal import Decimal
import json
import re
from statistics import median
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from ..domain import Contract
from ..evaluation.failures import Category, Issue, issue
from ..evaluation.runtime import RunOutcome
from ..evaluation.simulator import Mutation
from .dataset import Case, Origin, Reference, Split


class Checks(Contract):
    tool_selection: bool | None = None
    arguments: bool | None = None
    schema_compliance: bool | None = None
    abstention: bool | None = None
    final_state: bool | None = None


class CaseResult(Contract):
    case_id: str
    model: str
    split: Split
    origin: Origin
    status: Literal["pass", "fail", "skipped"]
    skip_reason: str | None = None
    injected: bool = False
    fault: str | None = None
    checks: Checks = Checks()
    failures: list[Issue] = Field(default_factory=list)
    unintended_side_effects: int = 0
    latency_ms: float | None = None
    provider_attempts: int = 0
    usage_missing: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    actual_spend_inr: Decimal = Decimal(0)
    estimated_equivalent_usd: Decimal | None = None
    remaining_requests: int | None = None
    remaining_tokens: int | None = None
    trace_ids: list[UUID] = Field(default_factory=list)


def exact(a: JsonValue, b: JsonValue) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def scalar_bfcl(value: JsonValue, allowed: JsonValue) -> bool:
    """Pinned checker semantics for selected flat scalar Python parameters."""
    if isinstance(value, str) and isinstance(allowed, str):
        def normalize(text: str) -> str:
            return re.sub(r"[ ,./_\-*^]", "", text).lower().replace("'", '"')
        return normalize(value) == normalize(allowed)
    if type(value) in {int, float} and type(allowed) in {int, float}:
        return value == allowed
    return exact(value, allowed)


def aggregate_flags(values: list[bool]) -> bool | None:
    return all(values) if values else None


def count_side_effects(case: Case, reference: Reference, observed: tuple[Mutation, ...]) -> int:
    if reference.final_state is None or case.initial_state is None:
        return 0
    intended = Counter((key, json.dumps(value, sort_keys=True)) for key, value in reference.final_state.items()
                       if not exact(case.initial_state.get(key), value))
    actual = Counter((event.record, json.dumps(event.current, sort_keys=True)) for event in observed)
    return sum((actual - intended).values())


def score(case: Case, reference: Reference, outcome: RunOutcome, model: str) -> CaseResult:
    failures = [entry.failure for entry in outcome.observed if entry.failure is not None]
    scenario = next((entry.injected for entry in outcome.observed if entry.injected is not None), None)
    injected = scenario is not None
    selected, arguments, schemas, abstentions = [], [], [], []
    comparator = scalar_bfcl if case.origin == "bfcl" else exact
    for index, expected in enumerate(reference.steps):
        entry = outcome.observed[index] if index < len(outcome.observed) else None
        output = entry.output if entry is not None else None
        step_injected = entry is not None and entry.injected is not None
        if expected.criterion == "tool":
            calls = output.tool_calls if output else []
            correct_tool = len(calls) == 1 and calls[0].name == expected.tool
            selected.append(correct_tool)
            alternatives = expected.alternatives or {}
            correct_arguments = correct_tool and calls[0].arguments.keys() == alternatives.keys() and all(
                any(comparator(calls[0].arguments[name], candidate) for candidate in values)
                for name, values in alternatives.items()
            )
            arguments.append(correct_arguments)
            if output is not None and entry is not None and entry.failure is None:
                if not correct_tool:
                    failures.append(issue(Category.INCORRECT_TOOL, "offline", injected=step_injected))
                elif not correct_arguments:
                    failures.append(issue(Category.INCORRECT_ARGUMENT_VALUES, "offline", injected=step_injected))
        elif expected.criterion == "abstain":
            correct_abstention = output is not None and not output.tool_calls
            abstentions.append(correct_abstention)
            if output is not None and not correct_abstention:
                failures.append(issue(Category.UNEXPECTED_TOOL_CALL, "offline", injected=step_injected))
        else:
            structured = output.structured if output else None
            schemas.append(structured is not None)
            if structured is not None and not exact(structured, expected.structured):
                failures.append(issue(Category.TASK_INCORRECT, "offline", injected=step_injected))
    final = None if reference.final_state is None else exact(outcome.final_state, reference.final_state)
    if final is False:
        failures.append(issue(Category.STATE_MISMATCH, "offline", injected=injected))
    effects = count_side_effects(case, reference, outcome.mutations)
    if effects:
        failures.append(issue(Category.SIDE_EFFECT, "offline"))
    checks = Checks(tool_selection=aggregate_flags(selected), arguments=aggregate_flags(arguments),
                    schema_compliance=aggregate_flags(schemas), abstention=aggregate_flags(abstentions), final_state=final)
    attempted = [entry for entry in outcome.observed if entry.provider_attempted]
    inputs = [entry.usage.input_tokens for entry in attempted if entry.usage and entry.usage.input_tokens is not None]
    outputs = [entry.usage.output_tokens for entry in attempted if entry.usage and entry.usage.output_tokens is not None]
    estimates = [entry.cost.estimated_equivalent_usd for entry in attempted if entry.cost.estimated_equivalent_usd is not None]
    quota = next((entry.quota for entry in reversed(outcome.observed) if entry.quota is not None), None)
    return CaseResult(case_id=case.id, model=model, split=case.split, origin=case.origin,
                      status="pass" if not failures and all(value is not False for value in checks.model_dump().values()) else "fail",
                      injected=injected, fault=scenario.value if scenario else None, checks=checks, failures=failures,
                      unintended_side_effects=effects, latency_ms=outcome.latency_ms, provider_attempts=len(attempted),
                      usage_missing=sum(not entry.usage or entry.usage.input_tokens is None or entry.usage.output_tokens is None
                                        for entry in attempted),
                      input_tokens=sum(inputs) if inputs else None, output_tokens=sum(outputs) if outputs else None,
                      actual_spend_inr=sum((entry.cost.actual_spend_inr for entry in outcome.observed), Decimal(0)),
                      estimated_equivalent_usd=sum(estimates, Decimal(0)) if estimates else None,
                      remaining_requests=quota.remaining_requests if quota else None,
                      remaining_tokens=quota.remaining_tokens if quota else None,
                      trace_ids=[entry.trace_id for entry in outcome.observed if entry.trace_id is not None])


def failure_statistics(results: list[CaseResult]) -> dict[str, dict[str, dict[str, int]]]:
    return {origin: {source: dict(sorted(Counter(
        failure.category.value for result in results for failure in result.failures
        if failure.origin == origin and ((failure.source == "offline") == (source == "offline"))
    ).items())) for source in ("runtime", "offline")} for origin in ("natural", "injected")}


def summarize(results: list[CaseResult]) -> dict[str, JsonValue]:
    active = [row for row in results if row.status != "skipped"]
    timings = [row.latency_ms for row in active if row.latency_ms is not None]
    totals: dict[str, JsonValue] = {}
    for field in Checks.model_fields:
        values = [getattr(row.checks, field) for row in active if getattr(row.checks, field) is not None]
        totals[field] = {"correct": sum(values), "eligible": len(values), "rate": sum(values) / len(values) if values else None}
    inputs = [row.input_tokens for row in active if row.input_tokens is not None]
    outputs = [row.output_tokens for row in active if row.output_tokens is not None]
    estimates = [row.estimated_equivalent_usd for row in active if row.estimated_equivalent_usd is not None]
    return {"passed": sum(row.status == "pass" for row in active), "evaluated": len(active),
            "task_success_rate": sum(row.status == "pass" for row in active) / len(active) if active else None,
            "skipped": len(results) - len(active), "checks": totals,
            "median_end_to_end_ms": median(timings) if timings else None,
            "provider_attempts": sum(row.provider_attempts for row in active),
            "attempts_missing_usage": sum(row.usage_missing for row in active),
            "reported_input_tokens": sum(inputs) if inputs else None,
            "reported_output_tokens": sum(outputs) if outputs else None,
            "unintended_side_effects": sum(row.unintended_side_effects for row in active),
            "actual_spend_inr": str(sum((row.actual_spend_inr for row in active), Decimal(0))),
            "estimated_equivalent_usd": str(sum(estimates, Decimal(0))) if estimates else None}

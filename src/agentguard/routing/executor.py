"""Deadline-bound inference and transactional simulation without answer access."""

import asyncio
from copy import deepcopy
from dataclasses import dataclass
import json
import time
from typing import Literal
from uuid import uuid4

from ..domain import Completion, Cost, InferenceRequest, Message, ProviderName
from ..engine import Engine
from ..evaluation.failures import Category, Issue, ValidationProblem, classify, issue
from ..evaluation.faults import FaultKind, PROVIDER_FAULTS, substitute
from ..evaluation.runtime import Observation, RunOutcome, Step, estimate_reservation
from ..evaluation.simulator import Simulator
from ..evaluation.validators import RuntimePolicy, inspect
from ..registry import POOL
from .contracts import Action, Attempt, Decision, Features, Limits, Policy, Remaining, RoutingResult
from .policies import Context, analyze, choose


@dataclass(frozen=True, slots=True)
class RequestStep:
    request: InferenceRequest
    constraints: RuntimePolicy
    initial_schema_mode: str = "native"


@dataclass(frozen=True, slots=True)
class Execution:
    result: RoutingResult
    observation: RunOutcome


class Budget:
    def __init__(self, limits: Limits) -> None:
        self.limits = limits
        self.started = time.perf_counter()
        self.attempts = 0
        self.inputs = 0
        self.outputs = 0

    def snapshot(self, step: int, recovery: int) -> Remaining:
        return Remaining(attempts=max(0, self.limits.attempts - self.attempts),
                         input_reservation_tokens=max(0, self.limits.input_tokens - self.inputs),
                         output_reservation_tokens=max(0, self.limits.output_tokens - self.outputs),
                         wall_ms=max(0, self.limits.wall_ms - (time.perf_counter() - self.started) * 1000),
                         workflow_steps=max(0, self.limits.workflow_steps - step),
                         recovery_attempts_this_step=max(0, self.limits.recoveries_per_step - recovery))

    def charge(self, request: InferenceRequest, provider_input: int | None, provider_output: int | None) -> None:
        self.attempts += 1
        self.inputs += max(input_reservation(request), provider_input or 0)
        self.outputs += max(request.max_output_tokens, provider_output or 0)


def input_reservation(request: InferenceRequest) -> int:
    return estimate_reservation(request) - request.max_output_tokens


def wire_request(step: RequestStep, model: str, action: Action) -> InferenceRequest:
    request = step.request
    messages = list(request.messages)
    schema = request.json_schema
    if schema is not None and step.initial_schema_mode == "prompt" and action != Action.SCHEMA:
        messages.insert(0, Message(role="system", content="Return only one JSON object matching this public schema. "
                                   + schema.model_dump_json(exclude_none=True)))
        schema = None
    if action in {Action.REPAIR, Action.SCHEMA}:
        messages.insert(0, Message(role="system", content="The previous attempt failed output validation. "
                                   "Satisfy the requested format and declared tool names and argument types exactly."))
    if len(messages) > 16:
        raise ValueError("Message limit.")
    return request.model_copy(update={"model": model, "messages": messages, "json_schema": schema})


def budget_fits(request: InferenceRequest, remaining: Remaining) -> bool:
    return (remaining.attempts > 0 and remaining.workflow_steps > 0 and remaining.wall_ms > 0
            and input_reservation(request) <= remaining.input_reservation_tokens
            and request.max_output_tokens <= remaining.output_reservation_tokens)


def protected_failure() -> Issue:
    return issue(Category.WORKFLOW_CONSTRAINT_VIOLATION, "engine").model_copy(
        update={"recoverability": "blocked", "diagnostic": "Routing admission or execution budget prevented the step."})


class Router:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    async def eligible(self, step: RequestStep, features: Features, blocked_providers: set[ProviderName],
                       blocked_models: set[str], local_tools: bool, *, recovery: bool,
                       synthetic_model: str | None = None) -> tuple[list[str], dict[str, str]]:
        quota = await self.engine.store.groq_budget_snapshot(self.engine.settings)
        allowed, rejected = [], {}
        for model, spec in POOL.items():
            capability = spec.model
            name = capability.provider
            action = Action.SCHEMA if recovery and step.request.json_schema is not None else Action.INITIAL
            try:
                candidate = wire_request(step, model, action)
                # A repair prompt needs headroom even when native constraints were already on.
                repair = wire_request(step, model, Action.REPAIR) if recovery else candidate
                reserved = max(estimate_reservation(candidate), estimate_reservation(repair))
                fits = all(budget_fits(wire, features.remaining) for wire in (candidate, repair))
            except (ValueError, UnicodeError, RecursionError):
                rejected[model] = "request_shape_limit"
                continue
            if name in blocked_providers:
                reason = "provider_scope_blocked"
            elif model in blocked_models:
                reason = "model_unavailable"
            elif name not in self.engine.providers:
                reason = "provider_disabled"
            elif features.needs_tools and (not capability.supports_tools or name == ProviderName.OLLAMA and not local_tools):
                reason = "local_tool_execution_safety" if name == ProviderName.OLLAMA else "tools_unsupported"
            elif step.request.json_schema is not None and not capability.supports_json_schema:
                reason = "structured_output_unsupported"
            elif reserved > min(capability.context_tokens, 16_384):
                reason = "context_limit"
            elif not fits:
                reason = "execution_budget"
            elif model != synthetic_model and name == ProviderName.GROQ and (quota["paused"] or quota["day_requests"] <= 0
                                                or quota["minute_requests"] <= 0
                                                or reserved > min(quota["minute_tokens"], quota["day_tokens"])):
                reason = "provider_quota"
            else:
                allowed.append(model)
                continue
            rejected[model] = reason
        return allowed, rejected

    async def run(self, steps: list[RequestStep], policy: Policy, limits: Limits, *,
                  simulator: Simulator | None = None, explicit_local_tool_baseline: bool = False,
                  initial_model: str | None = None, initial_fault: FaultKind | None = None) -> Execution:
        if not steps:
            raise ValueError("A routing execution must have a first step.")
        budget = Budget(limits)
        decisions: list[Decision] = []
        attempts: list[Attempt] = []
        observed: list[Observation] = []
        blocked_providers: set[ProviderName] = set()
        blocked_models: set[str] = set()
        response = None
        failure = None
        feedback = None
        local_tools = simulator is not None and explicit_local_tool_baseline and policy == Policy.LOCAL

        for index, public_step in enumerate(steps):
            req = public_step.request
            if feedback is not None:
                req = req.model_copy(update={"messages": [Message(role="assistant", content=feedback), *req.messages]})
            step = RequestStep(req, public_step.constraints, public_step.initial_schema_mode)
            previous = None
            response = None
            failure = None
            injection_seen = None
            for recovery in range(limits.recoveries_per_step + 1):
                started_decision = time.perf_counter()
                remaining = budget.snapshot(index, recovery)
                features = analyze(req, step.constraints, remaining, simulator is not None)
                fault = initial_fault if index == 0 and recovery == 0 else None
                synthetic_model = initial_model if fault is not None and fault != FaultKind.TOOL_ERROR else None
                try:
                    async with asyncio.timeout(remaining.wall_ms / 1000):
                        eligible, rejected = await self.eligible(step, features, blocked_providers, blocked_models, local_tools,
                                                                recovery=bool(recovery), synthetic_model=synthetic_model)
                except TimeoutError:
                    decisions.append(Decision(step=index + 1, reason="execution_deadline", selected_model=None,
                                              eligible_models=[], rejected={model: "execution_deadline" for model in POOL},
                                              features=features, failure=failure.category if failure else None,
                                              action=Action.STOP, overhead_ms=round((time.perf_counter() - started_decision) * 1000, 3),
                                              outcome="not_dispatched"))
                    failure = failure or protected_failure()
                    break
                choice = choose(Context(policy, req.model, tuple(eligible), previous, failure, req.json_schema is not None, initial_model))
                overhead = round((time.perf_counter() - started_decision) * 1000, 3)
                decision = Decision(step=index + 1, reason=choice.reason, selected_model=choice.model, eligible_models=eligible,
                                    rejected=rejected, features=features, failure=failure.category if failure else None,
                                    action=choice.action, overhead_ms=overhead, outcome="not_dispatched")
                if choice.model is None:
                    decisions.append(decision)
                    failure = failure or protected_failure()
                    break
                wire = wire_request(step, choice.model, choice.action)
                if not budget_fits(wire, budget.snapshot(index, recovery)):
                    decisions.append(decision.model_copy(update={"reason": "budget_expired_after_analysis"}))
                    failure = failure or protected_failure()
                    break
                selected = choice.model
                provider = POOL[selected].model.provider
                trace_id = uuid4()
                response = None
                usage = None
                quota = None
                cost = Cost()
                failure = None
                code = ""
                provider_called = False
                attempted_at = time.perf_counter()
                # Provider and generated-output fault substitutes consume a logical attempt but no API call.
                if fault in PROVIDER_FAULTS:
                    category, status = PROVIDER_FAULTS[fault]
                    failure = issue(category, "provider", injected=True, upstream_status=status)
                elif fault is not None and fault != FaultKind.TOOL_ERROR:
                    response = substitute(fault, req.tools)
                else:
                    try:
                        async with asyncio.timeout(budget.snapshot(index, recovery).wall_ms / 1000):
                            result = await self.engine.infer(wire, evaluation_diagnostics=True, trace_id=trace_id)
                        response, usage, quota, cost = result.response, result.usage, result.quota, result.cost
                        provider_called = result.timings is not None
                        if result.error is not None:
                            code = result.error.code
                            failure = classify(result.error)
                    except TimeoutError:
                        failure = issue(Category.PROVIDER_TIMEOUT, "provider")
                        trace = await self.engine.trace(trace_id)
                        provider_called = trace.provider_attempted if trace is not None else None
                budget.charge(wire, usage.input_tokens if usage else None, usage.output_tokens if usage else None)
                if budget.inputs > limits.input_tokens or budget.outputs > limits.output_tokens:
                    failure = protected_failure()
                if failure is None and response is not None:
                    source: Literal["model", "simulator"] = "model"
                    try:
                        response = inspect(response, req.tools, req.json_schema, step.constraints)
                        if budget.snapshot(index, recovery).wall_ms <= 0:
                            failure = protected_failure()
                        elif simulator is not None and response.tool_calls:
                            source = "simulator"
                            staged = deepcopy(simulator)
                            effects = [staged.execute(call, f"{index}:{order}", inject_error=fault == FaultKind.TOOL_ERROR)
                                       for order, call in enumerate(response.tool_calls)]
                            next_feedback = "Simulated tool result: " + json.dumps(effects, sort_keys=True)
                            if budget.snapshot(index, recovery).wall_ms <= 0:
                                failure = protected_failure()
                            else:
                                simulator, feedback = staged, next_feedback
                    except ValidationProblem as bad:
                        failure = issue(bad.category, source, injected=fault is not None)
                injected = fault is not None and failure is not None and failure.origin == "injected"
                if injected:
                    injection_seen = fault
                if code == "model_unavailable":
                    blocked_models.add(selected)
                elif failure is not None and (failure.category in {Category.PROVIDER_UNAVAILABLE, Category.RATE_LIMIT}
                                              or failure.category == Category.PROVIDER_TIMEOUT):
                    blocked_providers.add(provider)
                if quota and (quota.remaining_requests == 0 or quota.remaining_tokens == 0):
                    blocked_providers.add(provider)
                if response is None and failure is None:
                    failure = issue(Category.UNKNOWN, "engine")
                attempts.append(Attempt(step=index + 1, model=selected, action=choice.action,
                                        trace_id=None if fault is not None and fault != FaultKind.TOOL_ERROR else trace_id,
                                        failure=failure, usage=usage, quota=quota, provider_called=provider_called,
                                        synthetic=bool(injected and fault != FaultKind.TOOL_ERROR),
                                        input_reserved=input_reservation(wire), output_reserved=wire.max_output_tokens,
                                        elapsed_ms=round((time.perf_counter() - attempted_at) * 1000, 3),
                                        actual_spend_inr=cost.actual_spend_inr, estimated_equivalent_usd=cost.estimated_equivalent_usd))
                decisions.append(decision.model_copy(update={"outcome": "success" if failure is None else "error"}))
                previous = selected
                if failure is None:
                    break
                response = None
                if recovery == limits.recoveries_per_step:
                    decisions.append(decision.model_copy(update={
                        "reason": "recovery_budget_exhausted", "selected_model": None, "action": Action.STOP,
                        "failure": failure.category, "outcome": "not_dispatched", "overhead_ms": 0.0,
                        "eligible_models": [],
                        "rejected": rejected | {candidate: "recovery_budget_exhausted" for candidate in eligible},
                        "features": analyze(req, step.constraints, budget.snapshot(index, recovery), simulator is not None),
                    }))
            observed.append(Observation(output=response, failure=failure, injected=injection_seen))
            if failure is not None:
                break
        elapsed = round((time.perf_counter() - budget.started) * 1000, 3)
        result = RoutingResult(id=uuid4(), policy=policy, status="error" if failure else "success", response=response,
                               failure=failure, decisions=decisions, attempts=attempts, output_latency_ms=elapsed,
                               remaining=budget.snapshot(len(observed), 0))
        return Execution(result, RunOutcome(tuple(observed), simulator.snapshot() if simulator else None,
                                            tuple(simulator.mutations) if simulator else (), elapsed))

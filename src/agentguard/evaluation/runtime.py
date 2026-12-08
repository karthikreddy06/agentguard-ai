"""Execute only public task instructions, using an isolated simulator when requested."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import json
import time
from typing import Literal, TYPE_CHECKING
from uuid import UUID

from pydantic import Field

from ..domain import Completion, Contract, Cost, InferenceRequest, Message, Quota, Schema, Tool, Usage
from .failures import Category, Issue, ValidationProblem, classify, issue
from .faults import FaultKind, FaultPlan, PROVIDER_FAULTS, substitute
from .simulator import Family, Mutation, Simulator, State
from .validators import RuntimePolicy, inspect

if TYPE_CHECKING:
    from ..engine import Engine


class Step(Contract):
    prompt: str
    tools: list[Tool] = Field(default_factory=list)
    output_schema: Schema | None = None
    policy: RuntimePolicy = RuntimePolicy()


class RuntimeTask(Contract):
    id: str
    steps: list[Step] = Field(min_length=1, max_length=2)
    simulator: Family | None = None
    initial_state: State | None = None


@dataclass(frozen=True, slots=True)
class Observation:
    output: Completion | None = None
    failure: Issue | None = None
    trace_id: UUID | None = None
    usage: Usage | None = None
    cost: Cost = Cost()
    quota: Quota | None = None
    provider_attempted: bool = False
    injected: FaultKind | None = None


@dataclass(frozen=True, slots=True)
class RunOutcome:
    observed: tuple[Observation, ...]
    final_state: State | None
    mutations: tuple[Mutation, ...]
    latency_ms: float


def build_request(model: str, step: Step, seed: int, feedback: str | None = None) -> InferenceRequest:
    messages = [Message(role="user", content=step.prompt)]
    if feedback is not None:
        messages.insert(0, Message(role="assistant", content=feedback))
    return InferenceRequest(model=model, messages=messages, seed=seed, tools=step.tools,
                            json_schema=step.output_schema, max_output_tokens=128)


def estimate_reservation(request: InferenceRequest) -> int:
    return len(request.model_dump_json().encode("utf-8")) + request.max_output_tokens + 256


def eligible(kind: FaultKind, task: RuntimeTask, step: Step) -> bool:
    if kind == FaultKind.INVALID_JSON:
        return step.output_schema is not None
    if kind == FaultKind.TOOL_ERROR:
        return task.simulator is not None and step.policy.tool_mode == "required"
    if kind in {FaultKind.INVALID_TOOL, FaultKind.MALFORMED_ARGUMENT, FaultKind.MISSING_ARGUMENT}:
        return bool(step.tools) and step.policy.tool_mode != "forbidden"
    return True


async def execute(engine: "Engine", model: str, task: RuntimeTask, seed: int,
                  faults: FaultPlan | None = None,
                  before_request: Callable[[InferenceRequest], Awaitable[float]] | None = None) -> RunOutcome:
    start = time.perf_counter()
    simulator = Simulator(task.simulator, task.initial_state or {}) if task.simulator is not None else None
    observed: list[Observation] = []
    feedback = None
    wait_seconds = 0.0
    selected = faults.kind if faults is not None and faults.selects(task.id) else None
    for step in task.steps:
        kind = selected if selected is not None and eligible(selected, task, step) else None
        if kind is not None:
            selected = None
        if kind in PROVIDER_FAULTS:
            category, status = PROVIDER_FAULTS[kind]
            observed.append(Observation(failure=issue(category, "provider", injected=True, upstream_status=status), injected=kind))
            break
        data = Observation()
        if kind is not None and kind != FaultKind.TOOL_ERROR:
            output = substitute(kind, step.tools)
        else:
            request = build_request(model, step, seed, feedback)
            if before_request is not None:
                wait_seconds += await before_request(request)
            reply = await engine.infer(request, evaluation_diagnostics=True)
            failure = classify(reply.error) if reply.error is not None else None
            data = Observation(trace_id=reply.trace_id, usage=reply.usage, cost=reply.cost, quota=reply.quota,
                               provider_attempted=reply.timings is not None)
            if failure is not None:
                observed.append(Observation(failure=failure, trace_id=data.trace_id, usage=data.usage,
                                            cost=data.cost, quota=data.quota, provider_attempted=data.provider_attempted))
                break
            output = reply.response
        failure = None
        injected = kind is not None and kind != FaultKind.TOOL_ERROR
        source: Literal["model", "simulator"] = "model"
        try:
            if output is None:
                raise ValidationProblem(Category.UNKNOWN)
            output = inspect(output, step.tools, step.output_schema, step.policy)
            if simulator is not None:
                source = "simulator"
                effects = []
                for call in output.tool_calls:
                    effects.append(simulator.execute(call, f"{len(observed)}:{len(effects)}",
                                                     inject_error=kind == FaultKind.TOOL_ERROR))
                if effects:
                    feedback = "Simulated tool result: " + json.dumps(effects, sort_keys=True, ensure_ascii=True)
        except ValidationProblem as exc:
            injected = injected or (kind == FaultKind.TOOL_ERROR and exc.category == Category.TOOL_EXECUTION_FAILURE)
            failure = issue(exc.category, source, injected=injected)
        observed.append(Observation(output=output if failure is None else None, failure=failure, trace_id=data.trace_id,
                                    provider_attempted=data.provider_attempted, usage=data.usage, cost=data.cost,
                                    quota=data.quota, injected=kind if injected else None))
        if failure is not None:
            break
    return RunOutcome(tuple(observed), simulator.snapshot() if simulator else None,
                      tuple(simulator.mutations) if simulator else (),
                      round(max(0.0, time.perf_counter() - start - wait_seconds) * 1000, 3))

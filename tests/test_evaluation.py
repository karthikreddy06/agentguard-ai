"""Deterministic runtime, simulator, offline scoring, and fault regressions."""

import ast
from collections import Counter
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from agentguard.benchmarks.dataset import Benchmark, Reference, ReferenceStep
from agentguard.benchmarks.scoring import failure_statistics, scalar_bfcl, score, summarize
from agentguard.config import Settings
from agentguard.domain import Completion, ErrorKind, Failure, Schema, ToolCall
from agentguard.engine import open_engine
from agentguard.evaluation import runtime
from agentguard.evaluation.failures import Category, ValidationProblem, classify
from agentguard.evaluation.faults import FaultKind, FaultPlan
from agentguard.evaluation.runtime import RuntimeTask, Step, execute
from agentguard.evaluation.simulator import WORKFLOWS, Simulator, object_schema, workflow_tools
from agentguard.evaluation.validators import RuntimePolicy, inspect, parse_json, validate_call, validate_schema
from agentguard.registry import OLLAMA_LLAMA


def test_dataset_counts_family_isolation_and_unique_cases() -> None:
    benchmark = Benchmark()
    assert len({row.id for row in benchmark.cases}) == 60
    assert Counter((row.origin, row.split) for row in benchmark.cases) == {
        ("bfcl", "development"): 18, ("bfcl", "held_out"): 12,
        ("original", "development"): 18, ("original", "held_out"): 12,
    }
    for origin in ("bfcl", "original"):
        dev = {row.family for row in benchmark.select("development") if row.origin == origin}
        held = {row.family for row in benchmark.select("held_out") if row.origin == origin}
        assert dev.isdisjoint(held)
    assert all(case.split == "development" for case in benchmark.select("pilot"))
    assert all(case.split == "held_out" for case in benchmark.select("held_out_pilot"))
    assert len(benchmark.manifest["bfcl_cases"]) == 30


@pytest.mark.parametrize("bad", ['{', '{"a":1,"a":2}', '{"a":NaN}', '{"a":1e999}'])
def test_strict_json_syntax(bad: str) -> None:
    with pytest.raises(ValidationProblem) as raised:
        parse_json(bad)
    assert raised.value.category == Category.MALFORMED_JSON


def test_nested_schema_and_required_field_types() -> None:
    item = object_schema({"count": Schema(type="integer")})
    schema = object_schema({"rows": Schema(type="array", items=item)})
    assert parse_json('{"rows":[{"count":2}]}') == {"rows": [{"count": 2}]}
    validate_schema({"rows": [{"count": 2}]}, schema)
    for value in ({"rows": [{}]}, {"rows": [{"count": True}]}, {"rows": [], "extra": 1}, []):
        with pytest.raises(ValidationProblem) as raised:
            validate_schema(value, schema)
        assert raised.value.category == Category.SCHEMA_VIOLATION


@pytest.mark.parametrize(("name", "arguments", "category"), [
    ("other", {}, Category.UNKNOWN_TOOL),
    ("set_stock", {"sku": "A"}, Category.MISSING_TOOL_ARGUMENTS),
    ("set_stock", {"sku": "A", "quantity": 2, "priority": 1}, Category.UNEXPECTED_TOOL_ARGUMENTS),
    ("set_stock", {"sku": "A", "quantity": False}, Category.INVALID_TOOL_ARGUMENTS),
])
def test_tool_call_validation(name: str, arguments: dict, category: Category) -> None:
    tools = {tool.name: tool for tool in workflow_tools("inventory")}
    with pytest.raises(ValidationProblem) as raised:
        validate_call(ToolCall(name=name, arguments=arguments), tools)
    assert raised.value.category == category


def test_tool_abstention_required_and_instruction_constraints() -> None:
    tools = workflow_tools("inventory")
    call = ToolCall(name="get_stock", arguments={"sku": "A"})
    with pytest.raises(ValidationProblem) as abstention:
        inspect(Completion(tool_calls=[call]), tools, policy=RuntimePolicy(tool_mode="forbidden"))
    assert abstention.value.category == Category.UNEXPECTED_TOOL_CALL
    with pytest.raises(ValidationProblem) as required:
        inspect(Completion(content="plain"), tools, policy=RuntimePolicy(tool_mode="required"))
    assert required.value.category == Category.MISSING_REQUIRED_TOOL_CALL
    with pytest.raises(ValidationProblem) as too_many:
        inspect(Completion(tool_calls=[call, call]), tools, policy=RuntimePolicy(max_tool_calls=1))
    assert too_many.value.category == Category.WORKFLOW_CONSTRAINT_VIOLATION
    with pytest.raises(ValidationProblem) as instruction:
        inspect(Completion(content="done"), tools, policy=RuntimePolicy(required_text="READY"))
    assert instruction.value.category == Category.INSTRUCTION_VIOLATION


@pytest.mark.parametrize(("family", "initial", "new"), [
    ("orders", "open", "confirmed"), ("inventory", 10, 11), ("appointments", "09:00", "10:00"),
    ("support", "normal", "high"), ("shipments", "pending", "delivered"),
])
def test_all_simulators_isolate_reset_and_deduplicate(family: str, initial: str | int, new: str | int) -> None:
    flow = WORKFLOWS[family]
    first, other = Simulator(family, {"A": initial}), Simulator(family, {"A": initial})
    call = ToolCall(name=flow.write, arguments={flow.id_field: "A", flow.field: new})
    result = first.execute(call, "operation-1")
    result[flow.field] = initial
    assert first.execute(call, "operation-1")[flow.field] == new
    assert first.execute(call.model_copy(update={"id": "different-provider-id"}), "operation-1")[flow.field] == new
    assert first.snapshot() == {"A": new} and len(first.mutations) == 1
    assert other.snapshot() == {"A": initial}
    with pytest.raises(ValidationProblem):
        first.execute(ToolCall(name=flow.read, arguments={flow.id_field: "A"}), "operation-1")
    first.reset()
    assert first.snapshot() == {"A": initial} and first.mutations == []
    with pytest.raises(ValidationProblem) as injected:
        first.execute(call, "operation-1", inject_error=True)
    assert injected.value.category == Category.TOOL_EXECUTION_FAILURE and first.snapshot() == {"A": initial}


def test_simulator_state_constraints_and_invalid_calls() -> None:
    simulator = Simulator("appointments", {"A": "09:00", "B": "10:00"})
    with pytest.raises(ValidationProblem) as collision:
        simulator.execute(ToolCall(name="reschedule_appointment", arguments={"appointment_id": "A", "slot": "10:00"}), "x")
    assert collision.value.category == Category.WORKFLOW_CONSTRAINT_VIOLATION
    with pytest.raises(ValidationProblem) as invalid:
        simulator.execute(ToolCall(name="reschedule_appointment", arguments={"appointment_id": "A", "slot": 1}), "x")
    assert invalid.value.category == Category.INVALID_TOOL_ARGUMENTS
    with pytest.raises(ValidationProblem):
        simulator.execute(ToolCall(name="get_appointment", arguments={"appointment_id": "C"}), "x")
    assert simulator.snapshot() == {"A": "09:00", "B": "10:00"} and simulator.mutations == []


@pytest.mark.parametrize(("code", "category"), [
    ("timeout", Category.PROVIDER_TIMEOUT), ("connection_error", Category.PROVIDER_UNAVAILABLE),
    ("rate_limited", Category.RATE_LIMIT), ("access_denied", Category.AUTHENTICATION), ("bad", Category.UNKNOWN),
])
def test_provider_failure_classification_is_sanitized(code: str, category: Category) -> None:
    result = classify(Failure(kind=ErrorKind.PROVIDER, code=code, message="sensitive upstream text"))
    assert result.category == category and result.source == "provider"
    assert "sensitive upstream text" not in result.model_dump_json()
    assert result.recoverability in {"possible", "unknown", "blocked"}


def test_fault_selection_reproducible_and_nontrivial() -> None:
    population = [f"case{i}" for i in range(60)]
    plan = FaultPlan(kind=FaultKind.OUTAGE, seed=42, percent=45)
    first = [case for case in population if plan.selects(case)]
    assert first == [case for case in population if plan.selects(case)]
    assert 0 < len(first) < len(population)
    assert first != [case for case in population if plan.model_copy(update={"seed": 43}).selects(case)]


def local_reply(call: ToolCall) -> httpx.Response:
    return httpx.Response(200, json={"model": OLLAMA_LLAMA, "done": True, "done_reason": "stop",
                                    "message": {"content": "", "tool_calls": [{"function": {
                                        "name": call.name, "arguments": call.arguments,
                                    }}]}})


@pytest.mark.anyio
@pytest.mark.parametrize(("kind", "category"), [
    (FaultKind.INVALID_JSON, Category.MALFORMED_JSON), (FaultKind.INVALID_TOOL, Category.UNKNOWN_TOOL),
    (FaultKind.MISSING_ARGUMENT, Category.MISSING_TOOL_ARGUMENTS),
    (FaultKind.MALFORMED_ARGUMENT, Category.INVALID_TOOL_ARGUMENTS), (FaultKind.TOOL_ERROR, Category.TOOL_EXECUTION_FAILURE),
    (FaultKind.TIMEOUT, Category.PROVIDER_TIMEOUT), (FaultKind.HTTP_429, Category.RATE_LIMIT),
    (FaultKind.OUTAGE, Category.PROVIDER_UNAVAILABLE),
])
async def test_all_faults_enter_runtime_and_keep_provenance(tmp_path: Path, kind: FaultKind, category: Category) -> None:
    schema = object_schema({"count": Schema(type="integer")})
    step = Step(prompt="Synthetic extraction.", output_schema=schema) if kind == FaultKind.INVALID_JSON else Step(
        prompt="Inspect A.", tools=workflow_tools("inventory"), policy=RuntimePolicy(tool_mode="required"))
    case = RuntimeTask(id="replay", steps=[step], simulator="inventory", initial_state={"A": 4})
    calls = 0

    def provider(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return local_reply(ToolCall(name="get_stock", arguments={"sku": "A"}))

    async with open_engine(Settings(db_path=tmp_path / "faults.sqlite3"), ollama_transport=httpx.MockTransport(provider)) as engine:
        result = await execute(engine, OLLAMA_LLAMA, case, 7, FaultPlan(kind=kind))
    observation, = result.observed
    assert observation.failure is not None and observation.failure.category == category
    assert observation.failure.origin == "injected" and observation.injected == kind
    assert calls == int(kind == FaultKind.TOOL_ERROR)
    assert result.final_state == {"A": 4} and result.mutations == ()


@pytest.mark.anyio
async def test_runtime_remains_independent_of_offline_labels_and_side_effects(tmp_path: Path) -> None:
    benchmark = Benchmark()
    case = next(item for item in benchmark.cases if item.id == "inventory-update-a")
    task = RuntimeTask(id=case.id, steps=case.steps, simulator=case.simulator, initial_state=case.initial_state)
    seen: list[bytes] = []

    def provider(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return local_reply(ToolCall(name="set_stock", arguments={"sku": "INV-1B", "quantity": 18}))

    secret_marker = "offline-reference-marker"
    settings = Settings(db_path=tmp_path / "isolation.sqlite3", groq_api_key=SecretStr(secret_marker))
    async with open_engine(settings, ollama_transport=httpx.MockTransport(provider)) as engine:
        outcome = await execute(engine, OLLAMA_LLAMA, task, 7)
        assert outcome.observed[0].failure is None
        first = score(case, benchmark.reference(case.id), outcome, OLLAMA_LLAMA)
        replacement = Reference(id=case.id, steps=[ReferenceStep(criterion="tool", tool="set_stock",
                                                                  alternatives={"sku": ["INV-1B"], "quantity": [18]})],
                                final_state={"INV-1A": 10, "INV-1B": 18})
        repeated = await execute(engine, OLLAMA_LLAMA, task, 7)
        second = score(case, replacement, repeated, OLLAMA_LLAMA)
    assert first.status == "fail" and first.unintended_side_effects == 1 and second.status == "pass"
    assert {item.category for item in first.failures} == {Category.INCORRECT_ARGUMENT_VALUES, Category.STATE_MISMATCH, Category.SIDE_EFFECT}
    assert seen[0] == seen[1] and secret_marker.encode() not in seen[0]
    assert not any("benchmark" in (node.module or "") for node in ast.walk(ast.parse(Path(runtime.__file__).read_text()))
                   if isinstance(node, ast.ImportFrom))
    assert summarize([first])["reported_input_tokens"] is None
    assert summarize([first])["attempts_missing_usage"] == 1
    assert failure_statistics([first])["natural"]["offline"]["unintended_state_change"] == 1


def test_bfcl_scalar_rules() -> None:
    assert scalar_bfcl("A-B.C", "a b/c")
    assert scalar_bfcl(10, 10.0)
    assert not scalar_bfcl(True, 1)
    assert not scalar_bfcl("10", 10)

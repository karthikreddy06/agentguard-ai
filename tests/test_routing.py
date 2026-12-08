"""Policy, recovery, quota, budget and side-effect regressions."""

import asyncio
from pathlib import Path
import json

import httpx
from pydantic import SecretStr
import pytest

from agentguard.api import create_app
from agentguard.benchmarks.baseline import Baselines, reservation
from agentguard.benchmarks.dataset import Benchmark
from agentguard.benchmarks.routing_pilot import prepare, stats
from agentguard.benchmarks.scoring import CaseResult
from agentguard.config import Settings
from agentguard.domain import InferenceRequest, Message
from agentguard.engine import open_engine
from agentguard.evaluation.failures import Category
from agentguard.evaluation.faults import FaultKind
from agentguard.evaluation.simulator import Simulator, object_schema, workflow_tools
from agentguard.evaluation.validators import RuntimePolicy
from agentguard.domain import Schema
from agentguard.registry import GROQ_20B, GROQ_120B, GROQ_QWEN, OLLAMA_LLAMA
from agentguard.routing.contracts import Action, Limits, Policy
from agentguard.routing.executor import RequestStep, Router, input_reservation


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(db_path=tmp_path / "routing.sqlite3", groq_api_key=SecretStr("local-routing-test-secret"),
                    groq_free_plan_confirmed=True)


def text_request(model: str = GROQ_20B) -> InferenceRequest:
    return InferenceRequest(model=model, messages=[Message(role="user", content="Say READY.")], max_output_tokens=40)


def remote(payload: dict, content: str = "READY", calls: list[dict] | None = None,
           *, inputs: int = 19, outputs: int = 4) -> httpx.Response:
    return httpx.Response(200, json={
        "model": payload["model"], "choices": [{"message": {"content": content, "tool_calls": calls},
                                               "finish_reason": "stop"}],
        "usage": {"prompt_tokens": inputs, "completion_tokens": outputs}
    })


def native(name: str, args: dict) -> dict:
    return {"function": {"name": name, "arguments": json.dumps(args)}}


def local(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"model": OLLAMA_LLAMA, "done": True,
                                    "message": {"content": "READY"}, "prompt_eval_count": 10, "eval_count": 1})


def never(_: httpx.Request) -> httpx.Response:
    pytest.fail("Unexpected network attempt")


async def run_one(engine, step: RequestStep, policy: Policy = Policy.ADAPTIVE,
                  limits: Limits = Limits(), **kwargs):
    return (await Router(engine).run([step], policy, limits, **kwargs)).result


@pytest.mark.anyio
@pytest.mark.parametrize(("policy", "model"), [
    (Policy.LOCAL, OLLAMA_LLAMA), (Policy.GPT20, GROQ_20B), (Policy.GPT120, GROQ_120B), (Policy.QWEN, GROQ_QWEN),
])
async def test_pinned_policies_attempt_exact_model(settings: Settings, policy: Policy, model: str) -> None:
    async with open_engine(settings, groq_transport=httpx.MockTransport(lambda r: remote(json.loads(r.content))),
                           ollama_transport=httpx.MockTransport(local)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), policy)
    assert result.status == "success"
    assert len(result.attempts) == 1 and result.attempts[0].model == model


@pytest.mark.anyio
async def test_same_model_retry_and_fixed_order_receive_same_initial_failure(settings: Settings) -> None:
    step = RequestStep(text_request(), RuntimePolicy(required_text="READY"))
    seen: list[str] = []

    def mock(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["model"])
        return remote(body, "WRONG" if len(seen) % 2 else "READY")

    async with open_engine(settings, groq_transport=httpx.MockTransport(mock)) as engine:
        retry = await run_one(engine, step, Policy.RETRY)
        fixed = await run_one(engine, step, Policy.FIXED)
    assert seen == [GROQ_20B, GROQ_20B, GROQ_20B, GROQ_120B]
    assert retry.attempts[1].action == Action.RETRY and fixed.attempts[1].action == Action.SWITCH
    assert retry.attempts[0].failure == fixed.attempts[0].failure
    assert retry.attempts[0].failure.category == Category.INSTRUCTION_VIOLATION
    assert retry.status == fixed.status == "success"


@pytest.mark.anyio
async def test_capability_and_provider_scoped_fallback(settings: Settings) -> None:
    tool_request = text_request().model_copy(update={"tools": workflow_tools("inventory")})
    async with open_engine(settings, groq_transport=httpx.MockTransport(never),
                           ollama_transport=httpx.MockTransport(local)) as engine:
        safe = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), initial_fault=FaultKind.OUTAGE)
        blocked = await run_one(engine, RequestStep(tool_request, RuntimePolicy(tool_mode="required")),
                                initial_fault=FaultKind.HTTP_429)
        pinned_local = await run_one(engine, RequestStep(tool_request, RuntimePolicy(tool_mode="required")), Policy.LOCAL)
    assert safe.attempts[0].synthetic and safe.attempts[0].model == GROQ_20B
    assert safe.attempts[1].action == Action.LOCAL and safe.attempts[1].model == OLLAMA_LLAMA
    assert all(safe.decisions[1].rejected[model] == "provider_scope_blocked" for model in (GROQ_20B, GROQ_120B, GROQ_QWEN))
    assert blocked.status == pinned_local.status == "error"
    assert blocked.failure.category == Category.RATE_LIMIT
    assert len(blocked.attempts) == 1 and not pinned_local.attempts
    assert blocked.decisions[-1].rejected[OLLAMA_LLAMA] == "local_tool_execution_safety"


@pytest.mark.anyio
async def test_local_provider_failure_can_fall_forward_to_cloud(settings: Settings) -> None:
    def disconnected(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unavailable", request=request)

    async with open_engine(settings, groq_transport=httpx.MockTransport(lambda r: remote(json.loads(r.content))),
                           ollama_transport=httpx.MockTransport(disconnected)) as engine:
        result = await run_one(engine, RequestStep(text_request(OLLAMA_LLAMA), RuntimePolicy()),
                               Policy.FIXED)
    assert result.status == "success" and result.attempts[1].action == Action.FAILOVER
    assert result.attempts[1].model == GROQ_20B


@pytest.mark.anyio
async def test_schema_regeneration_and_unknown_tool_escalation(settings: Settings) -> None:
    schema = object_schema({"ready": Schema(type="boolean")})
    schema_request = text_request().model_copy(update={"json_schema": schema})

    def mock(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "response_format" in body:
            assert body["response_format"]["json_schema"]["strict"] is True
            return remote(body, '{"ready":true}')
        assert body["model"] == GROQ_120B
        return remote(body, "", [native("get_stock", {"sku": "X"})])

    async with open_engine(settings, groq_transport=httpx.MockTransport(mock)) as engine:
        repaired = await run_one(engine, RequestStep(schema_request, RuntimePolicy(), "prompt"), initial_fault=FaultKind.INVALID_JSON)
        switched = await run_one(engine, RequestStep(text_request().model_copy(update={"tools": workflow_tools("inventory")}),
                                                     RuntimePolicy()), initial_fault=FaultKind.INVALID_TOOL)
    assert repaired.status == "success" and repaired.attempts[1].action == Action.SCHEMA
    assert repaired.attempts[1].model == GROQ_20B
    assert switched.status == "success" and switched.attempts[1].action == Action.SWITCH


@pytest.mark.anyio
async def test_repair_rolls_back_partial_tool_batch_and_does_not_reexecute_prior_step(settings: Settings) -> None:
    request = text_request().model_copy(update={"tools": workflow_tools("inventory")})
    calls = 0

    def mock(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        payload = json.loads(req.content)
        if calls == 1:
            items = [native("set_stock", {"sku": "A", "quantity": 8})]
        elif calls == 2:
            items = [native("set_stock", {"sku": "B", "quantity": 11}),
                     native("set_stock", {"sku": "A", "quantity": -1})]
        else:
            assert "previous attempt failed" in payload["messages"][0]["content"]
            items = [native("set_stock", {"sku": "B", "quantity": 11})]
        return remote(payload, "", items)

    state = Simulator("inventory", {"A": 1, "B": 2})
    async with open_engine(settings, groq_transport=httpx.MockTransport(mock)) as engine:
        result = await Router(engine).run([RequestStep(request, RuntimePolicy())] * 2, Policy.ADAPTIVE, Limits(),
                                          simulator=state)
    assert result.result.status == "success" and calls == 3
    assert result.result.attempts[2].action == Action.REPAIR
    assert [entry.record for entry in result.observation.mutations] == ["A", "B"]
    assert result.observation.final_state == {"A": 8, "B": 11} and state.snapshot() == {"A": 1, "B": 2}


@pytest.mark.anyio
@pytest.mark.parametrize(("status", "code"), [(401, "invalid_api_key"), (400, "blocked_api_access")])
async def test_auth_and_billing_groups_never_retry(settings: Settings, status: int, code: str) -> None:
    def mock(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"code": code, "message": "omit private upstream"}})

    async with open_engine(settings, groq_transport=httpx.MockTransport(mock),
                           ollama_transport=httpx.MockTransport(never)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), Policy.FIXED)
    assert len(result.attempts) == 1 and result.decisions[-1].reason == "failure_requires_operator"
    assert "omit private upstream" not in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize("caps", [
    {"attempts": 1}, {"input_tokens": 1}, {"output_tokens": 1}, {"recoveries_per_step": 0},
])
async def test_attempt_token_and_recovery_caps(settings: Settings, caps: dict) -> None:
    async with open_engine(settings, groq_transport=httpx.MockTransport(never)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy(required_text="READY")), limits=Limits(**caps),
                               initial_fault=FaultKind.INVALID_TOOL)
    assert result.status == "error" and len(result.attempts) <= 1
    if "input_tokens" in caps or "output_tokens" in caps:
        assert not result.attempts


@pytest.mark.anyio
async def test_wall_deadline_and_provider_budget(settings: Settings) -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2)
        raise AssertionError("Not cancelled")

    async with open_engine(settings, groq_transport=httpx.MockTransport(slow),
                           ollama_transport=httpx.MockTransport(never)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), limits=Limits(wall_ms=70))
        assert result.failure.category == Category.PROVIDER_TIMEOUT and len(result.attempts) == 1
        assert result.attempts[0].usage is None and result.remaining.wall_ms == 0
        assert result.output_latency_ms < 600

    limited = settings.model_copy(update={"groq_tpm": 100})
    async with open_engine(limited, groq_transport=httpx.MockTransport(never),
                           ollama_transport=httpx.MockTransport(never)) as engine:
        withheld = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), Policy.GPT20)
    assert not withheld.attempts and withheld.decisions[0].rejected[GROQ_20B] == "provider_quota"


@pytest.mark.anyio
async def test_workflow_count_and_reported_usage_overflow(settings: Settings) -> None:
    req = text_request()
    async with open_engine(settings, groq_transport=httpx.MockTransport(lambda r: remote(json.loads(r.content)))) as engine:
        result = await Router(engine).run([RequestStep(req, RuntimePolicy())] * 2, Policy.GPT20, Limits(workflow_steps=1))
    assert len(result.result.attempts) == 1 and result.result.status == "error"
    assert result.result.decisions[-1].rejected[GROQ_20B] == "execution_budget"
    async with open_engine(settings, groq_transport=httpx.MockTransport(
            lambda r: remote(json.loads(r.content), inputs=1000))) as engine:
        excessive = await run_one(engine, RequestStep(req, RuntimePolicy()), Policy.GPT20,
                                  Limits(input_tokens=input_reservation(req) + 1))
    assert excessive.status == "error" and excessive.attempts[0].usage.input_tokens == 1000


@pytest.mark.anyio
async def test_adaptive_api_sanitizes_and_persists_history_and_traces(settings: Settings) -> None:
    app = create_app(settings, groq_transport=httpx.MockTransport(lambda req: remote(json.loads(req.content))))
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        prepared = {"request": text_request().model_dump(mode="json")}
        response = await client.post("/v1/infer/adaptive", json=prepared)
        assert response.status_code == 200 and response.json()["response"]["content"] == "READY"
        route = response.json()
        history = await client.get(f"/v1/routing/history/{route['id']}")
        assert history.status_code == 200 and "READY" not in history.text
        assert route["attempts"][0]["trace_id"]
        trace = await client.get(f"/v1/traces/{route['attempts'][0]['trace_id']}")
        assert trace.status_code == 200 and "READY" not in trace.text
        assert len((await client.get("/v1/routing/policies")).json()) == 7
        assert (await client.get("/v1/routing/recovery")).json()["window_executions"] == 1
        assert (await client.get("/v1/benchmarks")).status_code == 200
        prepared["request"]["messages"][0]["content"] = "local-routing-test-secret"
        rejected = await client.post("/v1/infer/adaptive", json=prepared)
        assert rejected.status_code == 422 and "local-routing-test-secret" not in rejected.text


@pytest.mark.anyio
async def test_baseline_checkpoint_is_deduplicated_and_preserves_prior_rows(settings: Settings) -> None:
    benchmark = Benchmark()
    case = next(case for case in benchmark.cases if case.id == "inventory-update-a")
    paths = [Path("reports/phase2-pilot.json"), Path("reports/phase2-heldout-cloud.json")]
    async with open_engine(settings) as engine:
        baseline = Baselines(engine, benchmark)
        baseline.initialize(paths + paths)
        assert len(baseline.completed()) == 36
        assert not baseline.claim(GROQ_20B, case, "one")
        fresh = next(c for c in benchmark.cases if (GROQ_20B, c.id) not in baseline.completed())
        assert baseline.claim(GROQ_20B, fresh, "one")
        assert not baseline.claim(GROQ_20B, fresh, "two")
        final = CaseResult(case_id=fresh.id, model=GROQ_20B, split=fresh.split, origin=fresh.origin, status="fail")
        baseline.finish(GROQ_20B, fresh, "one", final)
        assert not baseline.claim(GROQ_20B, fresh, "two") and len(baseline.completed()) == 37
        assert reservation(GROQ_20B, fresh)[0] == len(fresh.steps)


@pytest.mark.anyio
async def test_controlled_comparison_uses_public_steps_same_initial_model_and_fault(settings: Settings) -> None:
    benchmark = Benchmark()
    case = next(c for c in benchmark.cases if c.id == "orders-extract")
    steps = prepare(case, FaultKind.INVALID_JSON)
    sent = []

    def mock(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        sent.append(body)
        return remote(body, '{"order_id":"ORD-4A","status":"confirmed"}')

    async with open_engine(settings, groq_transport=httpx.MockTransport(mock)) as engine:
        outputs = [await Router(engine).run(steps, policy, Limits(), initial_model=GROQ_20B,
                                            initial_fault=FaultKind.INVALID_JSON)
                   for policy in (Policy.RETRY, Policy.FIXED, Policy.ADAPTIVE)]
    assert len(sent) == 3
    assert all(out.result.attempts[0].model == GROQ_20B and out.result.attempts[0].synthetic for out in outputs)
    assert len({out.result.attempts[0].failure.category for out in outputs}) == 1
    assert all("references.jsonl" not in json.dumps(body) for body in sent)
    assert stats([])["tasks"] == 0


@pytest.mark.anyio
async def test_model_specific_unavailability_allows_other_model_on_same_provider(settings: Settings) -> None:
    def mock(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["model"] == GROQ_20B:
            return httpx.Response(404, json={"error": {"code": "model_not_found"}})
        return remote(body)

    async with open_engine(settings, groq_transport=httpx.MockTransport(mock)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()))
    assert result.status == "success"
    assert result.attempts[1].model == GROQ_120B and result.attempts[1].action == Action.SWITCH
    assert result.decisions[1].rejected[GROQ_20B] == "model_unavailable"


@pytest.mark.anyio
async def test_controlled_provider_fault_requires_no_live_cloud_quota(settings: Settings) -> None:
    limited = settings.model_copy(update={"groq_tpm": 1})
    async with open_engine(limited, groq_transport=httpx.MockTransport(never),
                           ollama_transport=httpx.MockTransport(local)) as engine:
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), initial_model=GROQ_20B,
                               initial_fault=FaultKind.OUTAGE)
    assert result.attempts[0].synthetic and result.attempts[0].provider_called is False
    assert result.attempts[1].provider_called and result.attempts[1].action == Action.LOCAL


@pytest.mark.anyio
async def test_deadline_also_bounds_the_quota_snapshot(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_snapshot(self, current):
        await asyncio.sleep(2)
        raise AssertionError("Quota read was not cancelled")

    async with open_engine(settings, groq_transport=httpx.MockTransport(never),
                           ollama_transport=httpx.MockTransport(never)) as engine:
        monkeypatch.setattr(type(engine.store), "groq_budget_snapshot", slow_snapshot)
        result = await run_one(engine, RequestStep(text_request(), RuntimePolicy()), limits=Limits(wall_ms=70))
    assert not result.attempts and result.decisions[-1].reason == "execution_deadline"
    assert result.output_latency_ms < 600


@pytest.mark.anyio
async def test_injected_tool_execution_failure_repairs_without_double_commit(settings: Settings) -> None:
    request = text_request().model_copy(update={"tools": workflow_tools("inventory")})
    simulator = Simulator("inventory", {"A": 1})
    def provider(req: httpx.Request) -> httpx.Response:
        return remote(json.loads(req.content), "", [native("set_stock", {"sku": "A", "quantity": 3})])

    async with open_engine(settings, groq_transport=httpx.MockTransport(provider)) as engine:
        result = await Router(engine).run([RequestStep(request, RuntimePolicy(tool_mode="required"))],
                                          Policy.ADAPTIVE, Limits(), simulator=simulator,
                                          initial_model=GROQ_20B, initial_fault=FaultKind.TOOL_ERROR)
    first, repair = result.result.attempts
    assert first.failure.category == Category.TOOL_EXECUTION_FAILURE and first.failure.origin == "injected"
    assert repair.action == Action.REPAIR and result.result.status == "success"
    assert result.observation.final_state == {"A": 3} and len(result.observation.mutations) == 1
    assert simulator.snapshot() == {"A": 1}

"""Provider contracts, HTTP behavior, quota enforcement, and persistence with mock transports."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import stat
from uuid import UUID

import httpx
from pydantic import SecretStr
import pytest

from agentguard.api import create_app
from agentguard.config import ConfigurationError, Settings, load_settings
from agentguard.domain import ErrorKind, InferenceRequest, Message
from agentguard.engine import open_engine
from agentguard.registry import GROQ_20B, GROQ_120B, GROQ_QWEN, OLLAMA_LLAMA
from agentguard.storage import SQLiteStore


PRIVATE_VALUE = "mock-provider-secret-keep-private"
QUOTA_HEADERS = {
    "x-ratelimit-limit-requests": "1000", "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-requests": "999", "x-ratelimit-remaining-tokens": "7623",
    "x-ratelimit-reset-requests": "1m26.4s", "x-ratelimit-reset-tokens": "2s145ms",
}
TYPED_SCHEMA = {"type": "object", "properties": {"copies": {"type": "integer"}, "urgent": {"type": "boolean"}},
                "required": ["copies", "urgent"], "additionalProperties": False}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(db_path=tmp_path / "core.sqlite3", groq_api_key=SecretStr(PRIVATE_VALUE), groq_free_plan_confirmed=True)


def request_for(model: str) -> InferenceRequest:
    return InferenceRequest(model=model, messages=[Message(role="user", content="Return READY.")], max_output_tokens=64)


def groq_ok(model: str, message: dict[str, object] | None = None) -> httpx.Response:
    return httpx.Response(200, headers=QUOTA_HEADERS, json={
        "model": model, "choices": [{"message": message or {"content": "READY"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40,
                  "completion_tokens_details": {"reasoning_tokens": 4}, "total_time": 0.12, "queue_time": 0.01},
    })


def ollama_ok(message: dict[str, object] | None = None) -> httpx.Response:
    return httpx.Response(200, json={"model": OLLAMA_LLAMA, "done": True, "done_reason": "stop",
                                    "message": message or {"content": "READY"}, "prompt_eval_count": 30,
                                    "eval_count": 7, "total_duration": 50_000_000, "load_duration": 3_500_000})


@asynccontextmanager
async def app_client(settings: Settings, *, groq: Callable[[httpx.Request], httpx.Response] | None = None,
               ollama: Callable[[httpx.Request], httpx.Response] | None = None) -> AsyncIterator[httpx.AsyncClient]:
    def unexpected(_: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected provider invocation")

    app = create_app(settings, groq_transport=httpx.MockTransport(groq or unexpected),
                     ollama_transport=httpx.MockTransport(ollama or unexpected))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.mark.anyio
async def test_groq_tool_usage_quota_cost_and_private_trace(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {PRIVATE_VALUE}"
        payload = json.loads(request.content)
        assert payload["tools"][0]["function"]["parameters"] == TYPED_SCHEMA
        assert payload["tool_choice"] == "auto" and payload["service_tier"] == "on_demand"
        assert payload["reasoning_format"] == "hidden"
        return groq_ok(GROQ_20B, {"content": None, "tool_calls": [{"id": "call-1", "function": {
            "name": "read_ticket", "arguments": '{"copies":2,"urgent":false}',
        }}]})

    request = request_for(GROQ_20B).model_dump(mode="json")
    request["tools"] = [{"name": "read_ticket", "description": "Read ticket", "parameters": TYPED_SCHEMA}]
    async with app_client(settings, groq=handle) as client:
        result = await client.post("/v1/infer", json=request)
    assert result.status_code == 200
    response = result.json()
    assert response["response"]["tool_calls"][0]["arguments"] == {"copies": 2, "urgent": False}
    assert response["quota"]["request_reset_seconds"] == 86.4
    assert response["quota"]["token_reset_seconds"] == 2.145
    assert response["usage"]["reasoning_tokens"] == 4
    assert response["timings"]["provider_ms"] == 120.0
    assert Decimal(response["cost"]["actual_spend_inr"]) == 0
    assert Decimal(response["cost"]["estimated_equivalent_usd"]) == Decimal("0.0000087")
    trace = await SQLiteStore(settings.db_path).read_trace(UUID(response["trace_id"]))
    assert trace is not None and trace.outcome == "success" and trace.provider_attempted
    trace_json = trace.model_dump_json()
    assert PRIVATE_VALUE not in trace_json
    assert all(value not in trace_json for value in ("read_ticket", "READY", "copies"))
    assert stat.S_IMODE(settings.db_path.stat().st_mode) == 0o600


@pytest.mark.anyio
async def test_ollama_structured_output_and_timings(settings: Settings) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://127.0.0.1:11434/api/chat"
        assert "authorization" not in request.headers
        payload = json.loads(request.content)
        assert payload["format"] == TYPED_SCHEMA and payload["options"]["num_ctx"] == 4096
        return ollama_ok({"content": '{"copies":2,"urgent":false}'})

    request = request_for(OLLAMA_LLAMA).model_dump(mode="json")
    request["json_schema"] = TYPED_SCHEMA
    async with app_client(settings, ollama=handle) as client:
        response = await client.post("/v1/infer", json=request)
    assert response.status_code == 200
    body = response.json()
    assert body["response"]["structured"] == {"copies": 2, "urgent": False}
    assert body["usage"] == {"input_tokens": 30, "output_tokens": 7, "reasoning_tokens": None, "total_tokens": 37}
    assert body["timings"]["load_ms"] == 3.5
    assert body["timings"]["provider_ms"] == 50
    assert body["cost"]["estimated_equivalent_usd"] is None


@pytest.mark.anyio
async def test_health_discovery_and_disabled_provider(settings: Settings) -> None:
    def cloud(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/openai/v1/models"
        return httpx.Response(200, json={"data": [{"id": GROQ_20B}, {"id": GROQ_120B}, {"id": PRIVATE_VALUE}]})

    def local(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": OLLAMA_LLAMA}]})

    async with app_client(settings, groq=cloud, ollama=local) as client:
        assert (await client.get("/health")).json() == {"status": "ok", "sqlite_ready": True, "groq_enabled": True}
        response = await client.get("/v1/models")
    assert PRIVATE_VALUE not in response.text
    assert {entry["model"]["id"]: entry["availability"] for entry in response.json()} == {
        GROQ_20B: "available", GROQ_120B: "available", GROQ_QWEN: "unavailable", OLLAMA_LLAMA: "available",
    }

    disabled = settings.model_copy(update={"groq_free_plan_confirmed": False})
    async with app_client(disabled, ollama=local) as client:
        assert (await client.get("/v1/models")).json()[0]["availability"] == "disabled"
        refusal = await client.post("/v1/infer", json=request_for(GROQ_20B).model_dump(mode="json"))
    assert refusal.status_code == 503 and refusal.json()["error"]["code"] == "provider_disabled"


@pytest.mark.parametrize(("status", "upstream_code", "kind", "code", "api_status"), [
    (400, "tool_use_failed", "model_validation", "tool_use_failed", 422),
    (400, "json_validate_failed", "model_validation", "json_validate_failed", 422),
    (400, "invalid_request_error", "provider", "request_rejected", 502),
    (401, "invalid_api_key", "provider", "access_denied", 502),
    (404, "model_not_found", "provider", "model_unavailable", 404),
    (503, "service_unavailable", "provider", "upstream_failure", 502),
])
@pytest.mark.anyio
async def test_upstream_error_contract(settings: Settings, status: int, upstream_code: str, kind: str,
                                 code: str, api_status: int) -> None:
    attempts = 0

    def handle(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status, json={"error": {"code": upstream_code, "message": PRIVATE_VALUE,
                                                       "failed_generation": PRIVATE_VALUE}})

    async with app_client(settings, groq=handle) as client:
        result = await client.post("/v1/infer", json=request_for(GROQ_20B).model_dump(mode="json"))
    error = result.json()["error"]
    assert result.status_code == api_status and attempts == 1
    assert error["kind"] == kind and error["code"] == code and error["upstream_status"] == status
    assert PRIVATE_VALUE not in result.text and PRIVATE_VALUE.encode() not in settings.db_path.read_bytes()


@pytest.mark.parametrize(("field", "message"), [
    ("json_schema", {"content": '{"copies":true,"urgent":false}'}),
    ("json_schema", {"content": '{"copies":1,"copies":2,"urgent":false}'}),
    ("tools", {"tool_calls": [{"function": {"name": "read_ticket", "arguments": {"copies": 2, "urgent": "false"}}}]}),
    ("tools", {"tool_calls": [{"function": {"name": "other", "arguments": {"copies": 2, "urgent": False}}}]}),
])
@pytest.mark.anyio
async def test_locally_rejected_outputs(settings: Settings, field: str, message: dict[str, object]) -> None:
    request = request_for(OLLAMA_LLAMA).model_dump(mode="json")
    request[field] = TYPED_SCHEMA if field == "json_schema" else [
        {"name": "read_ticket", "description": "Read ticket", "parameters": TYPED_SCHEMA},
    ]
    async with app_client(settings, ollama=lambda _: ollama_ok(message)) as client:
        result = await client.post("/v1/infer", json=request)
    assert result.status_code == 422
    body = result.json()
    assert body["error"]["kind"] == "model_validation" and body["response"] is None
    assert body["usage"]["total_tokens"] == 37


@pytest.mark.anyio
async def test_inference_security_and_explicit_model(settings: Settings) -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return groq_ok(GROQ_120B)

    async with app_client(settings, groq=handle) as client:
        malformed = await client.post("/v1/infer", json={"model": PRIVATE_VALUE, "messages": []})
        sensitive = await client.post("/v1/infer", json={"model": GROQ_20B, "messages": [{"role": "user", "content": PRIVATE_VALUE}]})
        unknown = await client.post("/v1/infer", json=request_for("unregistered").model_dump(mode="json"))
        mismatch = await client.post("/v1/infer", json=request_for(GROQ_20B).model_dump(mode="json"))
    assert malformed.status_code == 422 and sensitive.status_code == 422
    assert sensitive.json()["error"]["code"] == "sensitive_input"
    assert unknown.status_code == 404 and unknown.json()["model"] is None
    assert mismatch.status_code == 502 and mismatch.json()["error"]["code"] == "invalid_response"
    assert all(PRIVATE_VALUE not in response.text for response in (malformed, sensitive, unknown, mismatch))
    assert PRIVATE_VALUE.encode() not in settings.db_path.read_bytes()


@pytest.mark.anyio
async def test_output_echo_is_withheld(settings: Settings) -> None:
    async with app_client(settings, ollama=lambda _: ollama_ok({"content": PRIVATE_VALUE})) as client:
        result = await client.post("/v1/infer", json=request_for(OLLAMA_LLAMA).model_dump(mode="json"))
    assert result.status_code == 422 and PRIVATE_VALUE not in result.text
    assert result.json()["error"]["kind"] == "model_validation"


@pytest.mark.parametrize(("status", "upstream_code", "expected"), [
    (429, "rate_limit_exceeded", "rate_limited"), (400, "blocked_api_access", "billing_restricted"),
])
@pytest.mark.anyio
async def test_provider_pause_persists_across_instances(settings: Settings, status: int, upstream_code: str, expected: str) -> None:
    attempts = 0

    def handle(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status, headers={"Retry-After": "4"}, json={"error": {"code": upstream_code}})

    async with app_client(settings, groq=handle) as client:
        first = await client.post("/v1/infer", json=request_for(GROQ_20B).model_dump(mode="json"))
    async with app_client(settings) as client:
        second = await client.post("/v1/infer", json=request_for(GROQ_120B).model_dump(mode="json"))
    assert attempts == 1 and first.json()["error"]["code"] == expected
    assert first.json()["quota"]["retry_after_seconds"] == 4
    assert second.status_code == 429 and second.json()["error"]["code"] == "provider_cooldown"


def test_request_budget_is_shared_atomically(settings: Settings) -> None:
    limited = settings.model_copy(update={"groq_rpm": 1})
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return groq_ok(json.loads(request.content)["model"])

    async def scenario() -> None:
        transport = httpx.MockTransport(handle)
        async with open_engine(limited, groq_transport=transport) as first, open_engine(limited, groq_transport=transport) as second:
            results = await asyncio.gather(first.infer(request_for(GROQ_20B)), second.infer(request_for(GROQ_120B)))
        assert calls == 1 and sorted(result.status for result in results) == ["error", "success"]
        failures = [result.error.code for result in results if result.error is not None]
        assert failures == ["request_budget_exhausted"]

    asyncio.run(scenario())
    with sqlite3.connect(limited.db_path) as db:
        assert db.execute("SELECT count(*) FROM execution_traces WHERE outcome != 'started'").fetchone() == (2,)


@pytest.mark.anyio
async def test_token_budget_rejects_before_network(settings: Settings) -> None:
    limited = settings.model_copy(update={"groq_tpm": 100})
    async with app_client(limited) as client:
        response = await client.post("/v1/infer", json=request_for(GROQ_20B).model_dump(mode="json"))
    assert response.status_code == 429 and response.json()["error"]["code"] == "token_budget_exhausted"


def test_concurrency_limit_queues_without_extra_dispatch(settings: Settings) -> None:
    limited = settings.model_copy(update={"queue_timeout_seconds": 0.02})

    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()

        async def handle(_: httpx.Request) -> httpx.Response:
            entered.set()
            await release.wait()
            return ollama_ok()

        async with open_engine(limited, ollama_transport=httpx.MockTransport(handle)) as engine:
            first = asyncio.create_task(engine.infer(request_for(OLLAMA_LLAMA)))
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                blocked = await engine.infer(request_for(OLLAMA_LLAMA))
                assert blocked.error is not None and blocked.error.code == "concurrency_limit"
            finally:
                release.set()
                assert (await first).status == "success"

    asyncio.run(scenario())


def test_provider_total_timeout_and_no_retry(settings: Settings) -> None:
    limited = settings.model_copy(update={"request_timeout_seconds": 0.02})
    calls = 0

    async def handle(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.2)
        return ollama_ok()

    async def scenario() -> None:
        async with open_engine(limited, ollama_transport=httpx.MockTransport(handle)) as engine:
            result = await engine.infer(request_for(OLLAMA_LLAMA))
        assert result.error is not None and result.error.kind == ErrorKind.PROVIDER
        assert result.error.code == "timeout" and calls == 1

    asyncio.run(scenario())


def test_configuration_checks_endpoint_and_hides_invalid_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dot_env = tmp_path / ".env"
    dot_env.write_text(f"GROQ_API_KEY={PRIVATE_VALUE}\nAGENTGUARD_GROQ_FREE_PLAN_CONFIRMED=true\n")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("AGENTGUARD_GROQ_FREE_PLAN_CONFIRMED", raising=False)
    loaded = load_settings(dot_env)
    assert loaded.groq_enabled and PRIVATE_VALUE not in repr(loaded) + loaded.model_dump_json()
    monkeypatch.setenv("AGENTGUARD_OLLAMA_URL", f"http://127.0.0.1@{PRIVATE_VALUE}.invalid")
    with pytest.raises(ConfigurationError) as raised:
        load_settings(dot_env)
    assert PRIVATE_VALUE not in str(raised.value)

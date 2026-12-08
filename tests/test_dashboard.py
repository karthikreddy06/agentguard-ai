"""Dashboard API coverage, provider admission and simulated workflow safety."""

from pathlib import Path
from decimal import Decimal

import httpx
from pydantic import SecretStr
import pytest

from agentguard.api import create_app
from agentguard.config import Settings
from agentguard.registry import GROQ_20B, OLLAMA_LLAMA


@pytest.mark.anyio
async def test_dashboard_uses_existing_quota_and_sanitized_trace_rows(tmp_path: Path) -> None:
    calls = 0
    secret = "dashboard-api-test-key"
    prompt = "private-text-kept-out-of-trace-637"

    def groq(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        assert request.url.path == "/openai/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {secret}"
        calls += 1
        return httpx.Response(200, json={"model": GROQ_20B,
                                         "choices": [{"message": {"content": "READY"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 6, "completion_tokens": 2, "total_tokens": 8}})

    settings = Settings(db_path=tmp_path / "quota.sqlite3", groq_api_key=SecretStr(secret),
                        groq_free_plan_confirmed=True, groq_rpm=1)
    app = create_app(settings, groq_transport=httpx.MockTransport(groq))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
    ) as client:
        body = {"mode": "manual", "request": {"model": GROQ_20B, "messages": [{"role": "user", "content": prompt}]}}
        denied = await client.post("/v1/dashboard/playground", json=body)
        assert denied.status_code == 403 and calls == 0
        body["allow_cloud"] = True
        accepted = (await client.post("/v1/dashboard/playground", json=body)).json()["result"]
        assert accepted["status"] == "success" and calls == 1
        stopped = (await client.post("/v1/dashboard/playground", json=body)).json()["result"]
        assert stopped["error"]["code"] == "request_budget_exhausted" and calls == 1

        found = await client.get("/v1/dashboard/traces", params={"q": accepted["trace_id"][:8], "limit": 1})
        assert found.status_code == 200 and found.json()["total"] == 1
        assert found.json()["items"][0]["trace"]["usage"]["total_tokens"] == 8
        assert prompt not in found.text and secret not in found.text
        counts = (await client.get("/v1/dashboard/trend")).json()
        assert sum(row["requests"] for row in counts["days"]) == 2
        assert sum(row["failures"] for row in counts["days"]) == 1
        for origin, status in (("http://127.0.0.1:5173", 200), ("https://example.org", 400)):
            response = await client.options("/v1/dashboard/playground", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            })
            assert response.status_code == status
            assert response.headers.get("access-control-allow-origin") == (origin if status == 200 else None)
    assert secret.encode() not in settings.db_path.read_bytes()
    assert prompt.encode() not in settings.db_path.read_bytes()


@pytest.mark.anyio
async def test_sandbox_recovers_and_never_uses_app_provider(tmp_path: Path) -> None:
    def unwelcome(_: httpx.Request) -> httpx.Response:
        pytest.fail("the application provider must never receive sandbox requests")

    app = create_app(Settings(db_path=tmp_path / "sandbox.sqlite3"), ollama_transport=httpx.MockTransport(unwelcome))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
    ) as client:
        scenario = {"family": "orders", "format": "workflow", "fault": "missing_argument"}
        for _ in range(2):
            response = await client.post("/v1/dashboard/sandbox", json=scenario)
            assert response.status_code == 200
            body = response.json()
            assert body["live_provider_calls"] == 0 and len(body["mutations"]) == 1
            assert body["initial_state"] == {"DEMO-01": "open"} and body["final_state"] == {"DEMO-01": "confirmed"}
            initial, repair = body["result"]["attempts"]
            assert initial["failure"]["origin"] == "injected" and repair["action"] == "same-model-repair"
            assert all(Decimal(item["actual_spend_inr"]) == 0 for item in (initial, repair))
        blocked = await client.post("/v1/dashboard/sandbox", json={"format": "text", "fault": "invalid_tool"})
        assert blocked.status_code == 422
        assert (await client.get("/v1/dashboard/traces")).json()["total"] == 0


@pytest.mark.anyio
async def test_routed_pilot_preserves_scoring_and_budget(tmp_path: Path) -> None:
    def unwelcome(_: httpx.Request) -> httpx.Response:
        pytest.fail("all provider faults in this pilot are synthetic")

    app = create_app(Settings(db_path=tmp_path / "policy.sqlite3"), ollama_transport=httpx.MockTransport(unwelcome))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
    ) as client:
        tasks = (await client.get("/v1/dashboard/benchmark-tasks", params={"split": "held_out"})).json()["items"]
        assert len(tasks) == 24 and all(set(row) == {"id", "split", "origin", "family", "steps"} for row in tasks)
        config = {"models": [OLLAMA_LLAMA], "policy": "always-local", "fault": {"kind": "provider_timeout"}}
        price = await client.post("/v1/evaluations/plan", json=config)
        assert price.status_code == 200 and price.json()["cloud_attempts_upper_bound"] == 0
        assert (await client.post("/v1/evaluations", json=config | {"selection": "all"})).status_code == 422
        launch = await client.post("/v1/evaluations", json=config)
        assert launch.status_code == 202
        await app.state.evaluations.wait()
        listing = (await client.get("/v1/dashboard/evaluation-runs", params={"limit": 1})).json()
        assert listing["total"] == 1 and listing["items"][0]["recorded_cases"] == 6
        result = (await client.get(f"/v1/evaluations/{launch.json()['id']}/results")).json()
        assert len(result["cases"]) == 6 and all(row["provider_attempts"] == 0 for row in result["cases"])
        assert result["failure_statistics"]["injected"]["runtime"]["provider_timeout"] > 0

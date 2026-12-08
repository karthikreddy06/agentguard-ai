"""Read-only analytics over separate operational and research measurements."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
from pydantic import SecretStr
import pytest

from agentguard.api import create_app
from agentguard.config import Settings
from agentguard.domain import Cost, ErrorKind, Failure, ProviderName, Timings, Trace, Usage
from agentguard.registry import GROQ_20B, OLLAMA_LLAMA
from agentguard.research.store import persist


@pytest.mark.anyio
async def test_trace_metrics_filtering_and_redaction(tmp_path: Path) -> None:
    secret = "analytics-regression-secret"
    app = create_app(Settings(db_path=tmp_path / "analytics.sqlite3", groq_api_key=SecretStr(secret)))
    moment = datetime(2026, 1, 2, tzinfo=timezone.utc)
    local_id, cloud_id = uuid4(), uuid4()
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        store = app.state.engine.store
        await store.write_trace(Trace(
            trace_id=local_id, started_at=moment, elapsed_ms=13, model=OLLAMA_LLAMA, provider=ProviderName.OLLAMA,
            outcome="success", provider_attempted=True, usage=Usage(input_tokens=11, output_tokens=0),
            timings=Timings(client_ms=10), cost=Cost(estimated_equivalent_usd=Decimal("0.0001")),
        ))
        await store.write_trace(Trace(
            trace_id=cloud_id, started_at=moment + timedelta(seconds=1), elapsed_ms=21,
            model=GROQ_20B, provider=ProviderName.GROQ, outcome="error", provider_attempted=True,
            error=Failure(kind=ErrorKind.PROVIDER, code="timeout", message="Provider deadline expired."),
        ))
        all_metrics = (await client.get("/v1/analytics/overview")).json()
        assert all_metrics["traces"] == 2 and all_metrics["provider_attempts"] == 2
        assert all_metrics["reported_input_tokens"] == 11 and all_metrics["reported_output_tokens"] == 0
        assert all_metrics["attempts_missing_usage"] == all_metrics["attempts_missing_estimate"] == 1
        assert all_metrics["known_estimated_equivalent_usd"] == "0.0001"
        assert all_metrics["trace_latency"] == {"n": 2, "median_ms": 17, "p95_ms": 21, "p95_small_sample": True}
        cloud_metrics = (await client.get("/v1/analytics/usage", params={"provider": "groq"})).json()
        assert cloud_metrics["reported_output_tokens"] is None and cloud_metrics["known_estimated_equivalent_usd"] is None
        assert (await client.get("/v1/analytics/latency")).json()["provider_latency"]["median_ms"] == 10
        failures = (await client.get("/v1/analytics/failures", params={"outcome": "error"})).json()
        assert failures["categories"] == {"provider_timeout": 1}
        model_metrics = (await client.get("/v1/analytics/models", params={"model": OLLAMA_LLAMA})).json()
        assert set(model_metrics) == {OLLAMA_LLAMA} and model_metrics[OLLAMA_LLAMA]["traces"] == 1
        recent = (await client.get("/v1/analytics/traces", params={"limit": 1})).json()
        second = (await client.get("/v1/analytics/traces", params={"limit": 1, "offset": 1})).json()
        assert recent["total"] == 2 and recent["items"][0]["trace_id"] == str(cloud_id)
        assert second["items"][0]["trace_id"] == str(local_id)
        interval = {"since": moment.isoformat(), "until": (moment + timedelta(seconds=1)).isoformat()}
        assert (await client.get("/v1/analytics/traces", params=interval)).json()["total"] == 1
        response = await client.get("/v1/analytics/traces", params={"provider": secret, "limit": -1})
        assert response.status_code == 422 and secret not in response.text
        assert "response" not in recent["items"][0] and "messages" not in recent["items"][0]


@pytest.mark.anyio
async def test_research_and_benchmark_discovery_stay_separate(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=tmp_path / "experiments.sqlite3"))
    run_id = str(uuid4())
    metadata = {"id": run_id, "created_at": "2026-01-01T00:00:00+00:00", "mode": "replay"}
    rows = [
        {"split": "development", "policy": "same-model-retry", "scenario": "clean"},
        {"split": "held_out", "policy": "fixed-order-fallback", "scenario": "provider_outage"},
        {"split": "held_out", "policy": "fixed-order-fallback", "scenario": "provider_outage"},
    ]
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        persist(app.state.engine.store, metadata, {"tasks": 3}, rows)
        listed = (await client.get("/v1/analytics/experiments", params={"mode": "replay", "limit": 1})).json()
        assert listed["items"] == [metadata]
        assert (await client.get("/v1/analytics/experiments", params={"mode": "live_local"})).json()["total"] == 0
        results = (await client.get(f"/v1/analytics/experiments/{run_id}", params={
            "split": "held_out", "policy": "fixed-order-fallback", "scenario": "provider_outage",
            "limit": 1, "offset": 1,
        })).json()
        assert results["total"] == 2 and results["items"] == [rows[2]] and results["run_summary"] == {"tasks": 3}
        assert (await client.get(f"/v1/analytics/experiments/{uuid4()}")).status_code == 404
        assert (await client.get("/v1/analytics/overview")).json()["traces"] == 0
        assert (await client.get("/v1/analytics/recovery")).json()["logical_attempts"] == 0
        benchmark = (await client.get("/v1/analytics/benchmarks", params={"split": "held_out"})).json()
        assert all(v["recorded"] == 0 and v["pending"] == 24 for v in benchmark["models"].values())


@pytest.mark.anyio
async def test_policy_and_provider_analytics_use_runtime_records(tmp_path: Path) -> None:
    async def local(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": OLLAMA_LLAMA}]})
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={
            "model": OLLAMA_LLAMA, "message": {"content": "READY"}, "done": True,
            "prompt_eval_count": 8, "eval_count": 1,
        })

    app = create_app(Settings(db_path=tmp_path / "routing.sqlite3"), ollama_transport=httpx.MockTransport(local))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/v1/infer/adaptive", json={
            "request": {"model": OLLAMA_LLAMA, "messages": [{"role": "user", "content": "Respond READY."}]},
            "policy": "always-local",
        })
        assert response.status_code == 200
        policies = (await client.get("/v1/analytics/policies", params={"policy": "always-local"})).json()
        assert list(policies) == ["always-local"]
        assert policies["always-local"]["runtime_successes"] == policies["always-local"]["provider_attempts"] == 1
        assert policies["always-local"]["reported_input_tokens"] == 8
        availability = (await client.get("/v1/analytics/providers")).json()
        states = {item["model"]["id"]: item["availability"] for item in availability["models"]}
        assert states[OLLAMA_LLAMA] == "available" and states[GROQ_20B] == "disabled"

"""Evaluation endpoint, persistence, quota, and security tests."""

import asyncio
from pathlib import Path

import httpx
from pydantic import SecretStr
import pytest

from agentguard.api import create_app
from agentguard.config import Settings
from agentguard.registry import GROQ_20B


async def finished(client: httpx.AsyncClient, run_id: str) -> dict:
    for _ in range(150):
        response = await client.get(f"/v1/evaluations/{run_id}")
        assert response.status_code == 200
        if response.json()["state"] not in {"running", "queued"}:
            return response.json()
        await asyncio.sleep(0.02)
    pytest.fail("evaluation did not finish")


@pytest.mark.anyio
async def test_evaluation_api_planning_faults_status_results_and_restart(tmp_path: Path) -> None:
    private = "test-secret-local-only"

    def reject(_: httpx.Request) -> httpx.Response:
        pytest.fail("synthetic HTTP 429 must not contact a provider")

    settings = Settings(db_path=tmp_path / "api.sqlite3", groq_api_key=SecretStr(private), groq_free_plan_confirmed=True)
    app = create_app(settings, groq_transport=httpx.MockTransport(reject))
    config = {"models": [GROQ_20B], "fault": {"kind": "http_429", "seed": 11}}
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                  base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        catalog = (await client.get("/v1/benchmarks")).json()
        assert catalog["benchmarks"][0]["cases"] == 60
        assert "reference" not in str(catalog)
        plan = await client.post("/v1/evaluations/plan", json=config)
        assert plan.json()["cloud_attempts_upper_bound"] == 7
        invalid = await client.post("/v1/evaluations", json={"models": [private]})
        assert invalid.status_code == 422 and private not in invalid.text
        created = await client.post("/v1/evaluations", json=config)
        assert created.status_code == 202
        run_id = created.json()["id"]
        assert (await finished(client, run_id))["state"] == "completed"
        failures = (await client.get(f"/v1/evaluations/{run_id}/failures")).json()
        assert failures["injected"]["runtime"] == {"rate_limit_exhaustion": 6}
        results = (await client.get(f"/v1/evaluations/{run_id}/results")).json()
        assert len(results["cases"]) == 6 and private not in str(results)
        assert results["models"][GROQ_20B]["injected"]["reported_output_tokens"] is None
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                  base_url="http://test") as client:
        assert (await client.get(f"/v1/evaluations/{run_id}")).json()["recorded_cases"] == 6
        assert (await client.get("/v1/evaluations/00000000-0000-0000-0000-000000000000/results")).status_code == 404
    assert private.encode() not in settings.db_path.read_bytes()


@pytest.mark.anyio
async def test_evaluation_shares_admission_quota_and_limits_active_runs(tmp_path: Path) -> None:
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def cloud(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return httpx.Response(400, json={"error": {"code": "tool_use_failed",
                                                   "failed_generation": "omit-source-data"}})

    settings = Settings(db_path=tmp_path / "quota.sqlite3", groq_api_key=SecretStr("test-only-credential"),
                        groq_free_plan_confirmed=True, groq_rpm=1)
    app = create_app(settings, groq_transport=httpx.MockTransport(cloud))
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                  base_url="http://test") as client:
        created = await client.post("/v1/evaluations", json={"models": [GROQ_20B]})
        run_id = created.json()["id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert (await client.post("/v1/evaluations", json={"models": [GROQ_20B]})).status_code == 429
        release.set()
        assert (await finished(client, run_id))["state"] == "partial"
        report = await client.get(f"/v1/evaluations/{run_id}/results")
        assert "omit-source-data" not in report.text
        assert calls == 1
        assert sum(row["status"] == "skipped" for row in report.json()["cases"]) == 4


@pytest.mark.anyio
async def test_shutdown_preserves_interrupted_evaluation(tmp_path: Path) -> None:
    entered = asyncio.Event()

    async def slow(_: httpx.Request) -> httpx.Response:
        entered.set()
        await asyncio.sleep(60)
        raise AssertionError("unexpectedly completed mock request")

    settings = Settings(db_path=tmp_path / "interrupted.sqlite3")
    app = create_app(settings, ollama_transport=httpx.MockTransport(slow))
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                  base_url="http://test") as client:
        response = await client.post("/v1/evaluations", json={"models": ["llama3.2:1b"]})
        assert response.status_code == 202
        await asyncio.wait_for(entered.wait(), 2)
        run_id = response.json()["id"]
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                  base_url="http://test") as client:
        result = await client.get(f"/v1/evaluations/{run_id}")
        assert result.json()["state"] == "interrupted" and result.json()["recorded_cases"] == 0

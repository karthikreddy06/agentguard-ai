"""One synthetic inference per provider through the FastAPI entry point."""

from pathlib import Path
from uuid import UUID

import httpx
import pytest

from agentguard.api import create_app
from agentguard.config import load_settings
from agentguard.registry import GROQ_20B, OLLAMA_LLAMA
from agentguard.storage import SQLiteStore


@pytest.mark.live
@pytest.mark.parametrize("model", [OLLAMA_LLAMA, GROQ_20B])
@pytest.mark.anyio
async def test_live_provider_through_api(tmp_path: Path, model: str) -> None:
    settings = load_settings().model_copy(update={"db_path": tmp_path / "live.sqlite3"})
    if model == GROQ_20B and not settings.groq_enabled:
        pytest.skip("Groq live inference requires the Free-plan flag and a configured key")
    if model == OLLAMA_LLAMA:
        request = {"model": model, "messages": [{"role": "user", "content": 'Return only the JSON object {"tag":"READY"}.'}],
                   "max_output_tokens": 32, "json_schema": {"type": "object", "properties": {"tag": {"type": "string"}},
                                                            "required": ["tag"], "additionalProperties": False}}
    else:
        request = {"model": model, "messages": [{"role": "user", "content": "Use the read_label tool for sample code AG-1."}],
                   "max_output_tokens": 128,
                   "tools": [{"name": "read_label", "description": "Look up the label for a sample code.",
                              "parameters": {"type": "object", "properties": {"sample_code": {"type": "string"}},
                                             "required": ["sample_code"], "additionalProperties": False}}]}
    app = create_app(settings)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/health")).status_code == 200
        catalog = await client.get("/v1/models")
        statuses = {entry["model"]["id"]: entry["availability"] for entry in catalog.json()}
        assert statuses[model] == "available"
        response = await client.post("/v1/infer", json=request)
    body = response.json()
    assert response.status_code == 200, body.get("error")
    assert body["model"] == model and body["cost"]["actual_spend_inr"] == "0"
    assert body["usage"]["total_tokens"] > 0
    if model == OLLAMA_LLAMA:
        assert body["response"]["structured"] == {"tag": "READY"}
    else:
        call, = body["response"]["tool_calls"]
        assert call["name"] == "read_label" and call["arguments"] == {"sample_code": "AG-1"}
    trace = await SQLiteStore(settings.db_path).read_trace(UUID(body["trace_id"]))
    assert trace is not None and trace.outcome == "success" and trace.provider_attempted
    assert trace.timings is not None and trace.usage is not None
    quota = trace.quota.remaining_requests if trace.quota is not None else None
    print(f"{model} HTTP {response.status_code}, latency {trace.timings.client_ms:.1f} ms, "
          f"tokens {trace.usage.input_tokens}/{trace.usage.output_tokens}, requests remaining {quota}, "
          f"SQLite {settings.db_path.stat().st_size} bytes")

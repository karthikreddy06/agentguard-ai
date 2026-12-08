"""Serve disposable browser-test data and in-process provider responses."""

import argparse
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

import httpx
import uvicorn

from agentguard.api import create_app
from agentguard.config import Settings
from agentguard.domain import ProviderName, Trace, Usage
from agentguard.registry import OLLAMA_LLAMA
from agentguard.research.store import persist
from agentguard.routing.contracts import RoutingResult

REPORTS = Path(__file__).resolve().parents[1] / "reports"


def provider(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/tags":
        return httpx.Response(200, json={"models": [{"name": OLLAMA_LLAMA}]})
    if request.url.path != "/api/chat":
        return httpx.Response(404)
    body = json.loads(request.content)
    content = '{"status":"READY"}' if body.get("format") else "READY"
    return httpx.Response(200, json={"model": OLLAMA_LLAMA, "message": {"content": content},
                                     "done": True, "prompt_eval_count": 20, "eval_count": 4})


async def seed(app) -> None:
    store = app.state.engine.store
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index in range(24):
        await store.write_trace(Trace(
            trace_id=uuid5(NAMESPACE_URL, f"agentguard-ci-fixture/{index}"),
            started_at=timestamp + timedelta(minutes=index * 10),
            elapsed_ms=125, model=OLLAMA_LLAMA, provider=ProviderName.OLLAMA,
            outcome="success", provider_attempted=True,
            usage=Usage(input_tokens=20, output_tokens=4, total_tokens=24),
        ))
    for trial in json.loads((REPORTS / "phase3-development.json").read_text())["cases"]:
        await app.state.routing_history.save(RoutingResult.model_validate_json(json.dumps(trial["routing"])))
    for folder in ("phase4-replay", "phase4-live-local"):
        path = REPORTS / folder
        metadata = json.loads((path / "manifest.json").read_text())
        summary = json.loads((path / "summary.json").read_text())
        rows = [json.loads(line) for line in (path / "results.jsonl").read_text().splitlines()]
        persist(store, metadata, summary, rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="agentguard-ci-") as tmp:
        app = create_app(Settings(db_path=Path(tmp) / "fixtures.sqlite3"), ollama_transport=httpx.MockTransport(provider))
        # Enter the real application lifespan before installing fixture data.
        lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def fixtures(application):
            async with lifespan(application):
                await seed(application)
                yield

        app.router.lifespan_context = fixtures
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()

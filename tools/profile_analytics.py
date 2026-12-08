"""Profile read-only analytics against the configured local SQLite data."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter

import httpx

from agentguard.api import create_app
from agentguard.config import load_settings
from agentguard.research.statistics import summarize_latency


async def profile(repeats: int) -> dict:
    settings = load_settings().model_copy(update={"groq_free_plan_confirmed": False})
    app = create_app(settings)
    paths = (
        "/v1/analytics/overview",
        "/v1/analytics/traces?limit=20",
        "/v1/analytics/policies",
        "/v1/analytics/benchmarks",
        "/v1/analytics/experiments?limit=10",
    )
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://profile"
    ) as client:
        measurements = {}
        for path in paths:
            (await client.get(path)).raise_for_status()
            samples = []
            for _ in range(repeats):
                started = perf_counter()
                response = await client.get(path)
                samples.append((perf_counter() - started) * 1000)
                response.raise_for_status()
            measurements[path] = summarize_latency(samples)
        db_bytes = settings.db_path.stat().st_size
        with app.state.engine.store.connection() as db:
            integrity, = db.execute("PRAGMA quick_check").fetchone()
            plan = db.execute("EXPLAIN QUERY PLAN SELECT metadata FROM execution_traces "
                              "ORDER BY started_at DESC,rowid DESC LIMIT 20").fetchall()
            sizes = {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in (
                "execution_traces", "routing_history", "research_cases", "research_runs",
            )}
    status = Path("/proc/self/status").read_text().splitlines()
    rss = int(next(line for line in status if line.startswith("VmHWM:")).split()[1])
    return {"utc": datetime.now(timezone.utc).isoformat(), "transport": "in-process ASGI, no provider calls",
            "process_peak_rss_kib": rss, "sqlite_bytes": db_bytes, "sqlite_quick_check": integrity,
            "sqlite_trace_page_plan": [row[-1] for row in plan], "table_rows": sizes, "latency_ms": measurements}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=30)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    print(json.dumps(asyncio.run(profile(args.repeats)), indent=2))


if __name__ == "__main__":
    main()

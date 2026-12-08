"""Sanitized dashboard projections and the isolated playground."""

import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field

from .analytics import Analytics, Page, TraceFilter
from .benchmarks.jobs import Run
from .config import Settings
from .domain import Contract, InferenceRequest, Message, ProviderName, Schema, Trace
from .engine import Engine, open_engine
from .evaluation.failures import classify
from .evaluation.faults import FaultKind
from .evaluation.simulator import Family, Simulator, WORKFLOWS, object_schema, workflow_tools
from .evaluation.validators import RuntimePolicy
from .registry import GROQ_20B, OLLAMA_LLAMA, POOL
from .routing.contracts import Action, Limits, Policy
from .routing.executor import RequestStep, Router

router = APIRouter(prefix="/v1/dashboard")
REPORTS = Path(__file__).resolve().parents[2] / "reports"


def metadata(analytics: Analytics, filters: TraceFilter) -> list[dict]:
    _, traces = analytics.traces(filters)
    linked = {}
    for route in analytics.routes(None):
        recoveries = sum(a.action != Action.INITIAL for a in route.attempts)
        for attempt in route.attempts:
            if attempt.trace_id:
                linked[attempt.trace_id] = (route, attempt, recoveries)
    rows = []
    for trace in sorted(traces, key=lambda trace: (trace.started_at, trace.trace_id), reverse=True):
        link = linked.get(trace.trace_id)
        route, attempt, recoveries = link if link else (None, None, 0)
        issue = attempt.failure if attempt and attempt.failure else (classify(trace.error) if trace.error else None)
        rows.append({"trace": trace.model_dump(mode="json"),
                     "policy": route.policy if route else None, "routing_id": route.id if route else None,
                     "recovery_attempts": recoveries, "failure": issue,
                     "validation": "rejected" if issue else trace.outcome,
                     "final_outcome": route.status if route else trace.outcome})
    return rows


@router.get("/traces")
async def traces(
    request: Request, filters: Annotated[TraceFilter, Depends()],
    q: Annotated[str, Query(max_length=64)] = "", policy: Policy | None = None,
    failure: Annotated[str, Query(max_length=80)] = "",
    failed: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20, offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    rows = await asyncio.to_thread(metadata, request.app.state.analytics, filters)
    rows = [r for r in rows if q.lower() in r["trace"]["trace_id"].lower() and
            (policy is None or r["policy"] == policy) and
            (not failed or r["failure"] is not None) and
            (not failure or (r["failure"] and r["failure"].category == failure))]
    return {"items": rows[offset:offset + limit], "total": len(rows), "limit": limit, "offset": offset}


@router.get("/trend")
async def trend(request: Request, filters: Annotated[TraceFilter, Depends()],
                bucket: Literal["hour", "day"] = "hour") -> dict:
    rows = await asyncio.to_thread(metadata, request.app.state.analytics, filters)
    buckets: dict[str, Counter[str]] = {}
    model_failures: dict[str, Counter[str]] = {}
    for row in reversed(rows):
        trace = Trace.model_validate_json(json.dumps(row["trace"]))
        timestamp = trace.started_at.astimezone(timezone.utc)
        day = (timestamp.replace(minute=0, second=0, microsecond=0).isoformat() if bucket == "hour"
               else timestamp.date().isoformat())
        count = buckets.setdefault(day, Counter())
        count["requests"] += 1
        if row["failure"] is not None:
            failure = row["failure"]
            count["failures"] += 1
            model_failures.setdefault(trace.model or "Unknown", Counter())[failure.category.value] += 1
    return {"days": [{"date": day, "requests": n["requests"], "failures": n["failures"]}
                     for day, n in buckets.items()], "model_failures": model_failures}


@router.get("/benchmark-tasks")
async def tasks(request: Request, split: Literal["development", "held_out"] | None = None) -> dict:
    benchmark = request.app.state.evaluations.benchmark
    return {"items": [{"id": case.id, "split": case.split, "origin": case.origin, "family": case.family,
                       "steps": len(case.steps)} for case in benchmark.cases if split is None or case.split == split]}


def recent_runs(engine: Engine, page: Page) -> dict:
    with engine.store.connection() as db:
        count, = db.execute("SELECT count(*) FROM evaluation_runs").fetchone()
        rows = db.execute("SELECT payload FROM evaluation_runs ORDER BY rowid DESC LIMIT ? OFFSET ?",
                          (page.limit, page.offset)).fetchall()
    return {"items": [Run.model_validate_json(raw) for (raw,) in rows], "total": count,
            "limit": page.limit, "offset": page.offset}


@router.get("/evaluation-runs")
async def runs(request: Request, page: Annotated[Page, Query()]) -> dict:
    return await asyncio.to_thread(recent_runs, request.app.state.engine, page)


@router.get("/historical-pilot")
async def historical_pilot() -> dict:
    """Project the versioned Phase 3 aggregate without shipping raw research files."""
    def load() -> dict:
        path = REPORTS / "phase3-development.json"
        if not path.is_file():
            return {"available": False, "policies": {}}
        stored = json.loads(path.read_text())
        return {"available": True, "policies": stored["summaries"]["natural"], "source": path.name}
    return await asyncio.to_thread(load)


class Play(Contract):
    request: InferenceRequest
    mode: Literal["manual", "adaptive"] = "manual"
    allow_cloud: bool = False
    policy: Policy = Field(default=Policy.ADAPTIVE, strict=False)
    budget: Limits = Limits()


@router.post("/playground")
async def playground(body: Play, request: Request) -> dict:
    engine = request.app.state.engine
    if body.request.model not in POOL:
        raise HTTPException(status_code=422, detail="Choose a registered model.")
    uses_cloud = (POOL[body.request.model].model.provider == ProviderName.GROQ if body.mode == "manual"
                  else body.policy != Policy.LOCAL)
    if uses_cloud and not body.allow_cloud:
        raise HTTPException(status_code=403, detail="Confirm cloud quota use before executing.")
    if body.mode == "manual":
        result = await engine.infer(body.request)
        return {"mode": "manual", "result": result}
    if engine.has_credential(body.request.model_dump_json()):
        raise HTTPException(status_code=422, detail="Remove credential-like input before inference.")
    step = RequestStep(body.request, RuntimePolicy())
    run = await Router(engine).run([step], body.policy, body.budget)
    await request.app.state.routing_history.save(run.result)
    return {"mode": "adaptive", "result": run.result}


class Sandbox(Contract):
    family: Family = "orders"
    format: Literal["workflow", "json", "text"] = "workflow"
    fault: FaultKind | None = Field(default=None, strict=False)
    policy: Policy = Field(default=Policy.ADAPTIVE, strict=False)
    budget: Limits = Limits()


@asynccontextmanager
async def sandbox_engine(handler: Callable[[httpx.Request], httpx.Response]) -> AsyncIterator[Engine]:
    with TemporaryDirectory(prefix="agentguard-sandbox-") as tmp:
        settings = Settings(db_path=Path(tmp) / "sandbox.sqlite3", groq_free_plan_confirmed=True,
                            groq_api_key="sandbox-placeholder")
        async with open_engine(settings, groq_transport=httpx.MockTransport(handler),
                               ollama_transport=httpx.MockTransport(handler)) as engine:
            yield engine


@router.post("/sandbox")
async def sandbox(body: Sandbox) -> dict:
    workflow = body.format == "workflow"
    wrong_mode = (
        body.fault in {FaultKind.INVALID_TOOL, FaultKind.MISSING_ARGUMENT, FaultKind.MALFORMED_ARGUMENT,
                       FaultKind.TOOL_ERROR} and not workflow
    ) or (body.fault == FaultKind.INVALID_JSON and body.format != "json")
    if wrong_mode:
        raise HTTPException(status_code=422, detail="Choose a fault compatible with the sandbox format.")
    flow = WORKFLOWS[body.family]
    values = (1, 2) if flow.kind == "integer" else flow.allowed[:2]
    record = "DEMO-01"
    initial = {record: values[0]} if workflow else None
    tools = workflow_tools(body.family) if workflow else []
    schema = object_schema({"status": Schema(type="string")}) if body.format == "json" else None
    prompt = (f"Change {record} to {values[1]} using the registered tool." if workflow
              else 'Return {"status":"READY"}.' if schema else "Reply READY.")
    model = OLLAMA_LLAMA if body.policy == Policy.LOCAL else GROQ_20B
    inference = InferenceRequest(model=model, messages=[Message(role="user", content=prompt)],
                                 tools=tools, json_schema=schema, max_output_tokens=64)
    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": OLLAMA_LLAMA}]})
        if request.url.path == "/openai/v1/models":
            return httpx.Response(200, json={"data": [{"id": k} for k, v in POOL.items()
                                                      if v.model.provider == ProviderName.GROQ]})
        model_id = json.loads(request.content)["model"]
        message = {"content": '{"status":"READY"}' if schema else "READY"}
        if workflow:
            args = {flow.id_field: record, flow.field: values[1]}
            message = {"content": "", "tool_calls": [{"function": {
                "name": flow.write, "arguments": args if model_id == OLLAMA_LLAMA else json.dumps(args)}}]}
        if model_id == OLLAMA_LLAMA:
            return httpx.Response(200, json={"model": model_id, "message": message, "done": True})
        return httpx.Response(200, json={"model": model_id, "choices": [{"message": message, "finish_reason": "stop"}]})
    step = RequestStep(inference, RuntimePolicy(tool_mode="required") if workflow else RuntimePolicy(),
                       "prompt" if body.fault == FaultKind.INVALID_JSON else "native")
    simulator = Simulator(body.family, initial) if initial else None
    async with sandbox_engine(reply) as engine:
        run = await Router(engine).run([step], body.policy, body.budget, simulator=simulator,
                                       explicit_local_tool_baseline=True, initial_model=None,
                                       initial_fault=body.fault)
    return {"mode": "simulated", "live_provider_calls": 0, "result": run.result, "initial_state": initial,
            "final_state": run.observation.final_state, "mutations": run.observation.mutations}

"""Read-only operational and experimental analytics over stored measurements."""

import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, Field

from .benchmarks.dataset import Benchmark
from .benchmarks.scoring import CaseResult, summarize
from .domain import ProviderName, Trace
from .engine import Engine
from .evaluation.failures import classify
from .registry import OLLAMA_LLAMA, POOL
from .research.statistics import summarize_latency
from .research.store import initialize_research
from .routing.contracts import Action, Policy, RoutingResult
from .storage import SQLiteStore

router = APIRouter(prefix="/v1/analytics")


class TraceFilter(BaseModel):
    model: str | None = None
    provider: ProviderName | None = None
    outcome: Literal["started", "success", "error"] | None = None
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None


class Page(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


def utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def trace_where(filters: TraceFilter) -> tuple[str, list[str]]:
    criteria = {"model=?": filters.model, "provider=?": filters.provider, "outcome=?": filters.outcome,
                "started_at>=?": utc(filters.since) if filters.since else None,
                "started_at<?": utc(filters.until) if filters.until else None}
    clauses = [key for key, value in criteria.items() if value is not None]
    params = [str(value) for value in criteria.values() if value is not None]
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def trace_metrics(traces: list[Trace]) -> dict:
    observed = [trace for trace in traces if trace.provider_attempted]
    usage = [trace.usage for trace in observed if trace.usage is not None]
    inputs = [item.input_tokens for item in usage if item.input_tokens is not None]
    outputs = [item.output_tokens for item in usage if item.output_tokens is not None]
    costs = [trace.cost.estimated_equivalent_usd for trace in observed
             if trace.cost.estimated_equivalent_usd is not None]
    terminal = [trace for trace in traces if trace.outcome != "started"]
    return {
        "traces": len(traces), "status": dict(Counter(trace.outcome for trace in traces)),
        "provider_attempts": len(observed),
        "reported_input_tokens": sum(inputs) if inputs else None,
        "reported_output_tokens": sum(outputs) if outputs else None,
        "attempts_missing_usage": sum(not trace.usage or trace.usage.input_tokens is None or
                                      trace.usage.output_tokens is None for trace in observed),
        "actual_spend_inr": str(sum((trace.cost.actual_spend_inr for trace in terminal), Decimal(0))),
        "known_estimated_equivalent_usd": str(sum(costs, Decimal(0))) if costs else None,
        "attempts_missing_estimate": len(observed) - len(costs),
        "trace_latency": summarize_latency(trace.elapsed_ms for trace in terminal),
        "provider_latency": summarize_latency(trace.timings.client_ms for trace in observed if trace.timings),
    }


def route_metrics(routes: list[RoutingResult]) -> dict:
    all_attempts = [attempt for route in routes for attempt in route.attempts]
    recovery = [attempt for attempt in all_attempts if attempt.action != Action.INITIAL]
    outcomes = defaultdict(Counter)
    for route in routes:
        for index, initial in enumerate(route.attempts):
            if initial.action != Action.INITIAL or initial.failure is None:
                continue
            bucket = outcomes[initial.failure.category.value]
            bucket["opportunities"] += 1
            if index + 1 < len(route.attempts):
                later = route.attempts[index + 1]
                if later.step == initial.step and later.action != Action.INITIAL:
                    bucket["attempted"] += 1
                    bucket["runtime_valid"] += int(later.failure is None)
    attempted = [attempt for attempt in all_attempts if attempt.provider_called]
    input_tokens = [a.usage.input_tokens for a in attempted if a.usage and a.usage.input_tokens is not None]
    output_tokens = [a.usage.output_tokens for a in attempted if a.usage and a.usage.output_tokens is not None]
    costs = [a.estimated_equivalent_usd for a in attempted if a.estimated_equivalent_usd is not None]
    return {"executions":len(routes),"runtime_successes":sum(route.status == "success" for route in routes),
            "logical_attempts":len(all_attempts), "provider_attempts":len(attempted),
            "reported_input_tokens":sum(input_tokens) if input_tokens else None,
            "reported_output_tokens":sum(output_tokens) if output_tokens else None,
            "attempts_missing_usage":sum(not a.usage or a.usage.input_tokens is None or
                                         a.usage.output_tokens is None for a in attempted),
            "attempts_missing_estimate":len(attempted)-len(costs),
            "actual_spend_inr":str(sum((a.actual_spend_inr for a in all_attempts), Decimal(0))),
            "known_estimated_equivalent_usd":str(sum(costs, Decimal(0))) if costs else None,
            "latency":summarize_latency(route.output_latency_ms for route in routes),
            "decision_overhead":summarize_latency(d.overhead_ms for route in routes for d in route.decisions
                                                  if d.overhead_ms > 0),
            "recovery_attempted":len(recovery),"recovery_validated":sum(a.failure is None for a in recovery),
            "recovery_by_failure":{name:dict(data) for name,data in outcomes.items()},
            "failure_categories":dict(Counter(a.failure.category.value for a in all_attempts if a.failure))}


class Analytics:
    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    def initialize(self) -> None:
        with self.store.connection() as db:
            initialize_research(db)

    def traces(self, filters: TraceFilter, page: Page | None = None) -> tuple[int, list[Trace]]:
        where, params = trace_where(filters)
        with self.store.connection() as db:
            count, = db.execute("SELECT count(*) FROM execution_traces" + where, params).fetchone()
            statement = "SELECT metadata FROM execution_traces" + where
            if page is not None:
                statement += " ORDER BY started_at DESC, rowid DESC LIMIT ? OFFSET ?"
                rows = db.execute(statement, [*params, page.limit, page.offset]).fetchall()
            else:
                rows = db.execute(statement, params).fetchall()
        return count, [Trace.model_validate_json(raw) for (raw,) in rows]

    def routes(self, policy: Policy | None) -> list[RoutingResult]:
        with self.store.connection() as db:
            if policy is None:
                rows = db.execute("SELECT metadata FROM routing_history").fetchall()
            else:
                rows = db.execute("SELECT metadata FROM routing_history WHERE json_extract(metadata,'$.policy')=?",
                                  (policy.value,)).fetchall()
        return [RoutingResult.model_validate_json(raw) for (raw,) in rows]

    def progress(self, benchmark: Benchmark, split: str | None = None) -> dict:
        revision = sha256(json.dumps(benchmark.manifest["derived_files"], sort_keys=True).encode()).hexdigest()
        with self.store.connection() as db:
            exists = db.execute("SELECT 1 FROM sqlite_schema WHERE name='baseline_checkpoint'").fetchone()
            cloud = db.execute("SELECT payload FROM baseline_checkpoint WHERE revision=? AND payload IS NOT NULL",
                               (revision,)).fetchall() if exists else []
            local = db.execute("""
                SELECT c.payload FROM evaluation_cases c JOIN evaluation_runs r ON c.run_id=r.id
                WHERE r.state='completed' AND json_extract(r.payload,'$.config.selection')='all'
                  AND json_type(r.payload,'$.config.fault')='null' AND json_extract(c.payload,'$.model')=?
                ORDER BY r.rowid DESC
            """, (OLLAMA_LLAMA,)).fetchall()
        unique = {}
        ids = {c.id for c in benchmark.cases if split is None or c.split == split}
        for (raw,) in cloud + local:
            item = CaseResult.model_validate_json(raw)
            if item.status != "skipped" and not item.injected and item.case_id in ids:
                unique.setdefault((item.model,item.case_id),item)
        results = {}
        for model in POOL:
            rows = [v for (name,_),v in unique.items() if model == name]
            results[model] = {"planned":len(ids),"recorded":len(rows),"pending":len(ids)-len(rows),**summarize(rows)}
        return {"benchmark":benchmark.manifest["id"],"split":split,"models":results}

    def experiments(self, mode: str | None, page: Page) -> dict:
        clause = " WHERE mode=?" if mode else ""
        filters = (mode,) if mode else ()
        with self.store.connection() as db:
            count, = db.execute("SELECT count(*) FROM research_runs"+clause,filters).fetchone()
            rows = db.execute("SELECT metadata FROM research_runs"+clause+
                              " ORDER BY created_at DESC,id LIMIT ? OFFSET ?", (*filters,page.limit,page.offset)).fetchall()
        return {"total":count,"limit":page.limit,"offset":page.offset,"items":[json.loads(raw) for (raw,) in rows]}

    def experiment(self, run_id: UUID, split: str | None, policy: Policy | None, scenario: str | None, page: Page,
                   injected: bool | None = None, case_query: str | None = None) -> dict | None:
        conditions = {"run_id":str(run_id),"split":split,"policy":policy.value if policy else None,"scenario":scenario}
        filters = {key:value for key,value in conditions.items() if value is not None}
        where = " AND ".join(f"{key}=?" for key in filters)
        params = tuple(filters.values())
        if injected is not None:
            where += " AND scenario<>?" if injected else " AND scenario=?"
            params += ("clean",)
        if case_query is not None:
            where += " AND instr(lower(json_extract(payload,'$.case_id')),lower(?))>0"
            params += (case_query,)
        with self.store.connection() as db:
            run = db.execute("SELECT metadata,summary FROM research_runs WHERE id=?", (str(run_id),)).fetchone()
            if run is None:
                return None
            count, = db.execute("SELECT count(*) FROM research_cases WHERE "+where,params).fetchone()
            rows = db.execute("SELECT payload FROM research_cases WHERE "+where+" ORDER BY ordinal LIMIT ? OFFSET ?",
                              (*params,page.limit,page.offset)).fetchall()
        return {"metadata":json.loads(run[0]),"run_summary":json.loads(run[1]),"total":count,"limit":page.limit,
                "offset":page.offset,"items":[json.loads(raw) for (raw,) in rows]}


def layer(request: Request) -> Analytics:
    return request.app.state.analytics


def engine(request: Request) -> Engine:
    return request.app.state.engine


@router.get("/overview")
async def overview(request: Request, filters: Annotated[TraceFilter, Query()]) -> dict:
    _, traces = await asyncio.to_thread(layer(request).traces, filters)
    return trace_metrics(traces)


@router.get("/latency")
async def latency(request: Request, filters: Annotated[TraceFilter, Query()]) -> dict:
    metrics = await overview(request, filters)
    return {key: metrics[key] for key in ("trace_latency", "provider_latency")}


@router.get("/usage")
async def usage(request: Request, filters: Annotated[TraceFilter, Query()]) -> dict:
    metrics = await overview(request, filters)
    return {key: metrics[key] for key in (
        "provider_attempts", "reported_input_tokens", "reported_output_tokens", "attempts_missing_usage",
        "actual_spend_inr", "known_estimated_equivalent_usd", "attempts_missing_estimate",
    )}


@router.get("/models")
async def model_performance(request: Request, filters: Annotated[TraceFilter, Query()]) -> dict:
    _, traces = await asyncio.to_thread(layer(request).traces, filters)
    return {model:trace_metrics([trace for trace in traces if trace.model == model]) for model in POOL
            if (filters.model is None or model == filters.model) and
            (filters.provider is None or POOL[model].model.provider == filters.provider)}


@router.get("/policies")
async def policy_performance(request: Request, policy: Policy | None = None) -> dict:
    routes = await asyncio.to_thread(layer(request).routes, policy)
    return {p.value:route_metrics([route for route in routes if route.policy == p])
            for p in Policy if policy is None or p == policy}


@router.get("/failures")
async def failures(request: Request, filters: Annotated[TraceFilter, Query()]) -> dict:
    _, traces = await asyncio.to_thread(layer(request).traces, filters)
    return {"source":"operational_inference_traces", "categories":dict(Counter(
        classify(trace.error).category.value for trace in traces if trace.error is not None))}


@router.get("/recovery")
async def recovery(request: Request, policy: Policy | None = None) -> dict:
    routes = await asyncio.to_thread(layer(request).routes, policy)
    return route_metrics(routes)


@router.get("/providers")
async def availability(request: Request) -> dict:
    runtime = engine(request)
    models = await runtime.models()
    quota = await runtime.store.groq_budget_snapshot(runtime.settings)
    return {"models":[item.model_dump(mode="json") for item in models], "groq_gateway_quota":quota}


@router.get("/traces")
async def trace_page(request: Request, model: str | None = None, provider: ProviderName | None = None,
                     outcome: Literal["started", "success", "error"] | None = None,
                     since: AwareDatetime | None = None, until: AwareDatetime | None = None,
                     limit: Annotated[int, Query(ge=1, le=200)] = 50,
                     offset: Annotated[int, Query(ge=0)] = 0) -> dict:
    filters = TraceFilter(model=model, provider=provider, outcome=outcome, since=since, until=until)
    total,traces = await asyncio.to_thread(layer(request).traces, filters, Page(limit=limit,offset=offset))
    return {"total":total,"limit":limit,"offset":offset,"items":[trace.model_dump(mode="json") for trace in traces]}


@router.get("/benchmarks")
async def progress(request: Request, split: Literal["development", "held_out"] | None = None) -> dict:
    return await asyncio.to_thread(layer(request).progress, request.app.state.evaluations.benchmark, split)


@router.get("/experiments")
async def list_experiments(request: Request, page: Annotated[Page, Query()],
                           mode: Literal["replay", "live_local"] | None = None) -> dict:
    return await asyncio.to_thread(layer(request).experiments,mode,page)


@router.get("/experiments/{run_id}")
async def get_experiment(run_id: UUID, request: Request, split: Literal["development", "held_out"] | None = None,
                         policy: Policy | None = None, scenario: str | None = None,
                         injected: bool | None = None, q: Annotated[str | None, Query(max_length=80)] = None,
                         limit: Annotated[int, Query(ge=1, le=200)] = 50,
                         offset: Annotated[int, Query(ge=0)] = 0) -> dict:
    result = await asyncio.to_thread(layer(request).experiment,run_id,split,policy,scenario,
                                     Page(limit=limit,offset=offset),injected,q)
    if result is None:
        raise HTTPException(status_code=404,detail="Research run was not found.")
    return result

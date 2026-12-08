"""Adaptive inference and metadata-only routing history endpoints."""

import asyncio
from collections import Counter
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..domain import Trace
from ..engine import Engine
from ..evaluation.failures import Category
from ..registry import POOL
from ..storage import SQLiteStore
from .contracts import Action, AdaptiveRequest, Policy, RoutingResult
from .executor import RequestStep, Router
from .policies import PROFILE

router = APIRouter(prefix="/v1")


class History:
    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize)

    def _initialize(self) -> None:
        with self.store.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS routing_history (id TEXT PRIMARY KEY, metadata TEXT NOT NULL)")

    async def save(self, result: RoutingResult) -> None:
        await asyncio.to_thread(self._save, result)

    def _save(self, result: RoutingResult) -> None:
        with self.store.connection() as db:
            db.execute("INSERT INTO routing_history VALUES (?,?)",
                       (str(result.id), result.model_dump_json(exclude={"response"})))

    async def read(self, limit: int = 100, routing_id: UUID | None = None) -> list[RoutingResult]:
        return await asyncio.to_thread(self._read, limit, routing_id)

    def _read(self, limit: int, routing_id: UUID | None) -> list[RoutingResult]:
        with self.store.connection() as db:
            if routing_id is None:
                rows = db.execute("SELECT metadata FROM routing_history ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
            else:
                rows = db.execute("SELECT metadata FROM routing_history WHERE id=?", (str(routing_id),)).fetchall()
        return [RoutingResult.model_validate_json(row[0]) for row in rows]


@router.get("/routing/policies")
async def policies() -> list[str]:
    return [policy.value for policy in Policy]


@router.get("/routing/models")
async def routing_models(request: Request) -> dict:
    engine: Engine = request.app.state.engine
    quota = await engine.store.groq_budget_snapshot(engine.settings)
    catalog = []
    for status in await engine.models():
        model = status.model
        spec = POOL[model.id]
        catalog.append({
            "declared": model.model_dump(mode="json"),
            "supported_modes": ["text"] + (["native_tools"] if model.supports_tools else []) +
            (["json_schema"] if model.supports_json_schema else []),
            "availability": status.availability,
            "development_observations": PROFILE["models"][model.id],
            "input_usd_per_million": str(spec.input_usd_per_million) if spec.input_usd_per_million is not None else None,
            "output_usd_per_million": str(spec.output_usd_per_million) if spec.output_usd_per_million is not None else None,
            "gateway_quota": quota if model.provider.value == "groq" else None,
        })
    return {"development_source": PROFILE["source"], "models": catalog}


@router.post("/infer/adaptive", response_model=RoutingResult)
async def adaptive(body: AdaptiveRequest, request: Request) -> JSONResponse:
    engine: Engine = request.app.state.engine
    history: History = request.app.state.routing_history
    if body.request.model not in POOL:
        raise HTTPException(status_code=422, detail="Select a registered model.")
    try:
        serialized = body.model_dump_json()
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(status_code=422, detail="Invalid UTF-8 request.") from None
    if engine.has_credential(serialized):
        raise HTTPException(status_code=422, detail="Remove credential-like input before inference.")
    step = RequestStep(body.request, body.constraints, body.initial_schema_mode)
    execution = await Router(engine).run([step], body.policy, body.budget)
    result = execution.result
    await history.save(result)
    statuses = {Category.PROVIDER_TIMEOUT: 504, Category.PROVIDER_UNAVAILABLE: 503,
                Category.RATE_LIMIT: 429, Category.AUTHENTICATION: 502}
    status = statuses.get(result.failure.category, 422) if result.failure else 200
    return JSONResponse(result.model_dump(mode="json"), status_code=status)


@router.get("/routing/history", response_model_exclude={"__all__": {"response"}})
async def history(request: Request) -> list[RoutingResult]:
    return await request.app.state.routing_history.read()


@router.get("/routing/history/{routing_id}", response_model_exclude={"response"})
async def decision_history(routing_id: UUID, request: Request) -> RoutingResult:
    records = await request.app.state.routing_history.read(routing_id=routing_id)
    if not records:
        raise HTTPException(status_code=404, detail="Routing execution was not found.")
    return records[0]


@router.get("/routing/recovery")
async def recovery_statistics(request: Request) -> dict:
    records = await request.app.state.routing_history.read()
    actions: Counter[str] = Counter()
    resolved: Counter[str] = Counter()
    for record in records:
        for attempt in record.attempts:
            if attempt.action == Action.INITIAL:
                continue
            actions[attempt.action.value] += 1
            if attempt.failure is None:
                resolved[attempt.action.value] += 1
    return {"window_executions": len(records), "recovery_attempts": dict(actions), "successful_steps": dict(resolved)}


@router.get("/traces/{trace_id}")
async def execution_trace(trace_id: UUID, request: Request) -> Trace:
    engine: Engine = request.app.state.engine
    trace = await engine.trace(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="Execution trace was not found.")
    return trace

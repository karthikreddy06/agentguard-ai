"""Bounded asynchronous evaluation jobs and SQLite result persistence."""

import asyncio
from collections import Counter
from datetime import datetime, timezone
import time
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, JsonValue, model_validator

from ..domain import Contract, InferenceRequest, ProviderName
from ..engine import Engine
from ..evaluation.failures import Category
from ..evaluation.faults import FaultPlan
from ..evaluation.runtime import RuntimeTask, build_request, estimate_reservation, execute
from ..registry import POOL
from ..storage import SQLiteStore
from .dataset import BENCHMARK_ID, Benchmark, Case, Selection
from .scoring import CaseResult, failure_statistics, score, summarize


RunState = Literal["queued", "running", "completed", "partial", "failed", "interrupted"]


class RunConfig(Contract):
    benchmark: Literal["agentguard-foundation-v1"] = BENCHMARK_ID
    selection: Selection = "pilot"
    models: list[str] = Field(min_length=1, max_length=4)
    seed: int = Field(default=7, ge=0, le=2**31 - 1)
    fault: FaultPlan | None = None
    max_quota_wait_seconds: float = Field(default=0.0, ge=0, le=65)

    @model_validator(mode="after")
    def registered_models(self) -> "RunConfig":
        if len(self.models) != len(set(self.models)) or any(model not in POOL for model in self.models):
            raise ValueError("Choose distinct registered models.")
        return self


class Budget(Contract):
    cases: int
    attempts_upper_bound: int
    cloud_attempts_upper_bound: int
    cloud_reserved_tokens_upper_bound: int
    local_attempts_upper_bound: int
    local_reserved_tokens_upper_bound: int
    cloud_selection_tpm: int
    cloud_selection_tpd: int


class Run(Contract):
    id: UUID
    created_at: datetime
    state: RunState
    config: RunConfig
    budget: Budget
    recorded_cases: int = 0
    note: str | None = None


class JobBusy(Exception):
    """This API worker already has its maximum number of active jobs."""


def planned_budget(config: RunConfig, cases: tuple[Case, ...], engine: Engine) -> Budget:
    totals: Counter[ProviderName] = Counter()
    reservations: Counter[ProviderName] = Counter()
    for model in config.models:
        provider = POOL[model].model.provider
        for case in cases:
            for index, step in enumerate(case.steps):
                feedback = "X" * 512 if index else None
                totals[provider] += 1
                reservations[provider] += estimate_reservation(build_request(model, step, config.seed, feedback))
    return Budget(cases=len(cases) * len(config.models), attempts_upper_bound=totals.total(),
                  cloud_attempts_upper_bound=totals[ProviderName.GROQ],
                  cloud_reserved_tokens_upper_bound=reservations[ProviderName.GROQ],
                  local_attempts_upper_bound=totals[ProviderName.OLLAMA],
                  local_reserved_tokens_upper_bound=reservations[ProviderName.OLLAMA],
                  cloud_selection_tpm=engine.settings.groq_tpm, cloud_selection_tpd=engine.settings.groq_tpd)


class EvaluationStore:
    def __init__(self, db: SQLiteStore) -> None:
        self.db = db

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize)

    def _initialize(self) -> None:
        with self.db.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS evaluation_runs (
                    id TEXT PRIMARY KEY, state TEXT NOT NULL, heartbeat REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evaluation_cases (
                    run_id TEXT NOT NULL, ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY (run_id, ordinal)
                );
            """)

    async def write(self, run: Run, row: CaseResult | None = None) -> None:
        write = asyncio.create_task(asyncio.to_thread(self._write, run, row))
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            await write
            raise

    def _write(self, run: Run, row: CaseResult | None) -> None:
        key = str(run.id)
        with self.db.connection() as db:
            db.execute("""
                INSERT INTO evaluation_runs VALUES (?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET state=excluded.state, heartbeat=excluded.heartbeat, payload=excluded.payload
            """, (key, run.state, time.time(), run.model_dump_json()))
            if row is not None:
                db.execute("INSERT INTO evaluation_cases VALUES (?, ?, ?)", (key, run.recorded_cases, row.model_dump_json()))

    async def run(self, run_id: UUID) -> Run | None:
        return await asyncio.to_thread(self._run, run_id)

    def _run(self, run_id: UUID) -> Run | None:
        with self.db.connection() as db:
            row = db.execute("SELECT payload, heartbeat FROM evaluation_runs WHERE id=?", (str(run_id),)).fetchone()
        if row is None:
            return None
        run = Run.model_validate_json(row[0])
        if run.state in {"running", "queued"} and row[1] < time.time() - 600:
            return run.model_copy(update={"state": "interrupted", "note": "Worker heartbeat expired."})
        return run

    async def results(self, run_id: UUID) -> list[CaseResult]:
        return await asyncio.to_thread(self._results, run_id)

    def _results(self, run_id: UUID) -> list[CaseResult]:
        with self.db.connection() as db:
            rows = db.execute("SELECT payload FROM evaluation_cases WHERE run_id=? ORDER BY ordinal", (str(run_id),)).fetchall()
        return [CaseResult.model_validate_json(row[0]) for row in rows]


class Evaluations:
    def __init__(self, engine: Engine, benchmark: Benchmark) -> None:
        self.engine = engine
        self.benchmark = benchmark
        self.store = EvaluationStore(engine.store)
        self.active: asyncio.Task[None] | None = None
        self.active_id: UUID | None = None
        self.admission = asyncio.Lock()

    async def launch(self, config: RunConfig) -> Run:
        async with self.admission:
            if self.active is not None and not self.active.done():
                raise JobBusy
            cases = self.benchmark.select(config.selection)
            run = Run(id=uuid4(), created_at=datetime.now(timezone.utc), state="queued", config=config,
                      budget=planned_budget(config, cases, self.engine))
            try:
                await self.store.write(run)
            except asyncio.CancelledError:
                await self.store.write(run.model_copy(update={"state": "interrupted", "note": "Job submission was cancelled."}))
                raise
            self.active_id = run.id
            self.active = asyncio.create_task(self._execute(run, cases))
            return run

    async def close(self) -> None:
        if self.active is not None and not self.active.done():
            self.active.cancel()
            try:
                await self.active
            except asyncio.CancelledError:
                pass
            if self.active_id is not None:
                run = await self.store.run(self.active_id)
                if run is not None and run.state in {"queued", "running"}:
                    await self.store.write(run.model_copy(update={"state": "interrupted", "note": "Worker shutdown interrupted the run."}))

    async def wait(self) -> None:
        if self.active is not None:
            await self.active

    async def _execute(self, run: Run, cases: tuple[Case, ...]) -> None:
        cloud_stopped = False
        skipped = False
        config = run.config

        async def pace(request: InferenceRequest) -> float:
            if POOL[request.model].model.provider != ProviderName.GROQ or config.max_quota_wait_seconds == 0:
                return 0.0
            wait = await self.engine.store.groq_minute_wait(estimate_reservation(request), self.engine.settings)
            if 0 < wait <= config.max_quota_wait_seconds:
                started = time.perf_counter()
                await asyncio.sleep(wait)
                return time.perf_counter() - started
            return 0.0

        try:
            run = run.model_copy(update={"state": "running"})
            await self.store.write(run)
            self.benchmark.verify_references()
            for model in config.models:
                spec = POOL[model].model
                for case in cases:
                    reason = None
                    if spec.provider == ProviderName.GROQ and cloud_stopped:
                        reason = "cloud_run_stopped"
                    elif spec.provider not in self.engine.providers:
                        reason = "provider_disabled"
                    elif any((step.tools and not spec.supports_tools) or
                             (step.output_schema is not None and not spec.supports_json_schema) for step in case.steps):
                        reason = "unsupported_capability"
                    if reason is not None:
                        row = CaseResult(case_id=case.id, model=model, split=case.split, origin=case.origin,
                                         status="skipped", skip_reason=reason)
                        skipped = True
                    else:
                        task = RuntimeTask(id=case.id, steps=case.steps, simulator=case.simulator, initial_state=case.initial_state)
                        outcome = await execute(self.engine, model, task, config.seed, config.fault, pace)
                        row = score(case, self.benchmark.reference(case.id), outcome, model)
                        if spec.provider == ProviderName.GROQ and any(
                            failure.origin == "natural" and (failure.category in {Category.RATE_LIMIT, Category.AUTHENTICATION}
                                                             or failure.upstream_status == 402
                                                             or failure.recoverability == "blocked" and failure.source == "provider")
                            for failure in row.failures
                        ):
                            cloud_stopped = True
                    run = run.model_copy(update={"recorded_cases": run.recorded_cases + 1})
                    await self.store.write(run, row)
            state = "partial" if skipped or cloud_stopped else "completed"
            await self.store.write(run.model_copy(update={"state": state}))
        except asyncio.CancelledError:
            await self.store.write(run.model_copy(update={"state": "interrupted", "note": "Worker shutdown interrupted the run."}))
            raise
        except Exception:
            await self.store.write(run.model_copy(update={"state": "failed", "note": "Evaluation stopped after an internal error."}))

    async def summary(self, run_id: UUID) -> dict[str, JsonValue]:
        results = await self.store.results(run_id)
        models = sorted({result.model for result in results})
        return {
            "models": {model: {
                mode: summarize([row for row in results if row.model == model and row.injected == (mode == "injected")])
                for mode in ("natural", "injected")
            } for model in models},
            "failure_statistics": failure_statistics(results),
            "cases": [result.model_dump(mode="json") for result in results],
        }

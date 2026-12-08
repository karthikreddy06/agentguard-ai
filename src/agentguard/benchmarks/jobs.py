"""Bounded asynchronous evaluation jobs and SQLite result persistence."""

import asyncio
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import time
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, JsonValue, model_validator

from ..domain import Contract, InferenceRequest, ProviderName
from ..engine import Engine
from ..evaluation.failures import Category
from ..evaluation.faults import FaultPlan
from ..evaluation.runtime import RuntimeTask, build_request, eligible, estimate_reservation, execute
from ..evaluation.simulator import Simulator
from ..registry import POOL
from ..routing.api import History
from ..routing.contracts import Action, Limits, Policy
from ..routing.executor import RequestStep, Router, wire_request
from ..routing.policies import ALWAYS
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
    policy: Policy | None = Field(default=None, strict=False)
    allow_cloud: bool = False

    @model_validator(mode="after")
    def registered_models(self) -> "RunConfig":
        if len(self.models) != len(set(self.models)) or any(model not in POOL for model in self.models):
            raise ValueError("Choose distinct registered models.")
        if self.policy is not None:
            if len(self.models) != 1 or self.selection not in {"pilot", "held_out_pilot"}:
                raise ValueError("Routed evaluations are single-model pilots.")
            pinned = ALWAYS.get(self.policy)
            if pinned is not None and self.models != [pinned]:
                raise ValueError("The model must match the pinned policy.")
            if self.policy != Policy.LOCAL and not self.allow_cloud:
                raise ValueError("Confirm possible cloud quota use for routed evaluations.")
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
                request = build_request(model, step, config.seed, feedback)
                if config.policy is None or config.policy in ALWAYS:
                    totals[provider] += 1
                    reservations[provider] += estimate_reservation(request)
                else:
                    public = RequestStep(request, step.policy)
                    for target in ProviderName:
                        totals[target] += 2
                        reservations[target] += 2 * max(
                            estimate_reservation(wire_request(public, candidate, Action.REPAIR))
                            for candidate, spec in POOL.items() if spec.model.provider == target
                        )
    attempts = sum(len(case.steps) for case in cases) * (2 if config.policy and config.policy not in ALWAYS
                                                         else len(config.models))
    return Budget(cases=len(cases) * len(config.models), attempts_upper_bound=attempts,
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

    async def routed_case(self, config: RunConfig, model: str, case: Case, task: RuntimeTask) -> CaseResult:
        assert config.policy is not None
        public = [RequestStep(build_request(model, step, config.seed), step.policy) for step in task.steps]
        fault = config.fault.kind if config.fault and config.fault.selects(case.id) else None
        if fault is not None and not eligible(fault, task, task.steps[0]):
            fault = None
        simulator = Simulator(task.simulator, task.initial_state or {}) if task.simulator else None
        runner = Router(self.engine)
        execution = await runner.run(public, config.policy, Limits(), simulator=simulator,
                                     explicit_local_tool_baseline=True, initial_fault=fault,
                                     initial_model=None if config.policy == Policy.ADAPTIVE else model)
        await History(self.engine.store).save(execution.result)
        row = score(case, self.benchmark.reference(case.id), execution.observation, model)
        attempts = execution.result.attempts
        dispatched = [attempt for attempt in attempts if attempt.provider_called]
        inputs = [a.usage.input_tokens for a in dispatched if a.usage and a.usage.input_tokens is not None]
        outputs = [a.usage.output_tokens for a in dispatched if a.usage and a.usage.output_tokens is not None]
        estimates = [a.estimated_equivalent_usd for a in dispatched if a.estimated_equivalent_usd is not None]
        quota = next((a.quota for a in reversed(attempts) if a.quota), None)
        intermediate = [a.failure for a in attempts if a.failure and a.failure not in row.failures]
        return row.model_copy(update={
            "failures": intermediate + row.failures, "provider_attempts": len(dispatched),
            "input_tokens": sum(inputs) if inputs else None, "output_tokens": sum(outputs) if outputs else None,
            "usage_missing": sum(not a.usage or a.usage.input_tokens is None or a.usage.output_tokens is None
                                 for a in dispatched),
            "estimated_equivalent_usd": sum(estimates, Decimal(0)) if estimates else None,
            "actual_spend_inr": sum((a.actual_spend_inr for a in attempts), Decimal(0)),
            "trace_ids": [a.trace_id for a in attempts if a.trace_id and a.provider_called is not False],
            "remaining_requests": quota.remaining_requests if quota else None,
            "remaining_tokens": quota.remaining_tokens if quota else None,
        })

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
                    may_use_cloud = spec.provider == ProviderName.GROQ or config.policy not in {None, Policy.LOCAL}
                    if may_use_cloud and cloud_stopped:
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
                        if config.policy is None:
                            outcome = await execute(self.engine, model, task, config.seed, config.fault, pace)
                            row = score(case, self.benchmark.reference(case.id), outcome, model)
                        else:
                            row = await self.routed_case(config, model, case, task)
                        if may_use_cloud and any(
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

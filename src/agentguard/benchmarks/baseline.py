"""Resume the fixed-model benchmark without rerunning recorded model/case pairs."""

import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import TypedDict
from uuid import uuid4

from ..config import load_settings
from ..domain import InferenceRequest, ProviderName
from ..engine import Engine, open_engine
from ..evaluation.failures import Category
from ..evaluation.runtime import RuntimeTask, build_request, estimate_reservation, execute
from ..registry import POOL
from .dataset import BENCHMARK_ID, Benchmark, Case
from .scoring import CaseResult, failure_statistics, score, summarize

CLOUD = tuple(model for model, spec in POOL.items() if spec.model.provider == ProviderName.GROQ)
LEASE_SECONDS = 600


class ModelPlan(TypedDict):
    recorded_all_splits: int
    pending_in_selection: int
    requests_upper: int
    reserved_tokens_upper: int
    pending_case_ids: list[str]


def reservation(model: str, case: Case) -> tuple[int, int]:
    return len(case.steps), sum(estimate_reservation(build_request(model, step, 7, "X" * 512 if i else None))
                                for i, step in enumerate(case.steps))


class Baselines:
    def __init__(self, engine: Engine, benchmark: Benchmark) -> None:
        self.engine = engine
        self.benchmark = benchmark
        self.revision = sha256(json.dumps(benchmark.manifest["derived_files"], sort_keys=True).encode()).hexdigest()

    def initialize(self, imports: list[Path]) -> None:
        cases = {case.id: case for case in self.benchmark.cases}
        with self.engine.store.connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS baseline_checkpoint (
                    revision TEXT, model TEXT, case_id TEXT, owner TEXT, expires REAL, payload TEXT, provenance TEXT,
                    PRIMARY KEY (revision, model, case_id)
                )
            """)
            for path in imports:
                data = json.loads(path.read_text())
                run = data["run"]
                if (run["state"] != "completed" or run["config"]["seed"] != 7
                        or run["config"]["fault"] is not None or run["config"]["benchmark"] != BENCHMARK_ID):
                    raise ValueError("Only completed clean seed-7 runs can seed baseline checkpoints.")
                allowed = {case.id for case in self.benchmark.select(run["config"]["selection"])}
                for raw in data["cases"]:
                    row = CaseResult.model_validate_json(json.dumps(raw))
                    case = cases.get(row.case_id)
                    if (row.model not in CLOUD or row.status == "skipped" or row.injected or row.case_id not in allowed
                            or case is None or row.split != case.split or row.origin != case.origin):
                        continue
                    db.execute("INSERT OR IGNORE INTO baseline_checkpoint VALUES (?,?,?,NULL,NULL,?,?)",
                               (self.revision, row.model, row.case_id, row.model_dump_json(), path.name))

    def completed(self) -> dict[tuple[str, str], tuple[CaseResult, str]]:
        with self.engine.store.connection() as db:
            rows = db.execute("SELECT model, case_id, payload, provenance FROM baseline_checkpoint "
                              "WHERE revision=? AND payload IS NOT NULL", (self.revision,)).fetchall()
        return {(model, case): (CaseResult.model_validate_json(raw), source) for model, case, raw, source in rows}

    def claim(self, model: str, case: Case, owner: str) -> bool:
        with self.engine.store.connection() as db:
            now = time.time()
            cursor = db.execute("""
                INSERT INTO baseline_checkpoint VALUES (?,?,?,?,?,NULL,NULL)
                ON CONFLICT (revision,model,case_id) DO UPDATE SET owner=excluded.owner, expires=excluded.expires
                WHERE baseline_checkpoint.payload IS NULL AND baseline_checkpoint.expires <= ?
            """, (self.revision, model, case.id, owner, now + LEASE_SECONDS, now))
            return cursor.rowcount == 1

    def finish(self, model: str, case: Case, owner: str, row: CaseResult | None) -> None:
        with self.engine.store.connection() as db:
            if row is None:
                db.execute("DELETE FROM baseline_checkpoint WHERE revision=? AND model=? AND case_id=? AND owner=? "
                           "AND payload IS NULL", (self.revision, model, case.id, owner))
            else:
                db.execute("UPDATE baseline_checkpoint SET payload=?, provenance='phase3', owner=NULL, expires=NULL "
                           "WHERE revision=? AND model=? AND case_id=? AND owner=?",
                           (row.model_dump_json(), self.revision, model, case.id, owner))

    def plan(self, split: str) -> dict[str, ModelPlan]:
        completed = self.completed()
        result = {}
        for model in CLOUD:
            pending = [case for case in self.benchmark.cases if (model, case.id) not in completed and
                       (split == "all" or case.split == split)]
            plan = [reservation(model, case) for case in pending]
            result[model] = {"recorded_all_splits": sum(key[0] == model for key in completed),
                             "pending_in_selection": len(pending), "requests_upper": sum(r for r, _ in plan),
                             "reserved_tokens_upper": sum(t for _, t in plan), "pending_case_ids": [c.id for c in pending]}
        return result

    def daily_headroom(self) -> tuple[int, int]:
        settings = self.engine.settings
        with self.engine.store.connection() as db:
            requests, tokens = db.execute("SELECT count(*), coalesce(sum(tokens),0) FROM groq_reservations "
                                          "WHERE reserved_at>?", (time.time() - 86_400,)).fetchone()
        return settings.groq_rpd - requests, settings.groq_tpd - tokens

    def daily_wait(self, required_tokens: int) -> float:
        """Time until enough shared daily capacity is available for another batch."""
        now = time.time()
        settings = self.engine.settings
        with self.engine.store.connection() as db:
            reservations = db.execute(
                "SELECT reserved_at, tokens FROM groq_reservations WHERE reserved_at>? ORDER BY reserved_at",
                (now - 86_400,),
            ).fetchall()
        requests = settings.groq_rpd - len(reservations)
        tokens = settings.groq_tpd - sum(tokens for _, tokens in reservations)
        if requests > 0 and tokens >= required_tokens:
            return 0.0
        for reserved_at, reserved_tokens in reservations:
            requests += 1
            tokens += reserved_tokens
            if requests > 0 and tokens >= required_tokens:
                return max(0.0, reserved_at + 86_400 - now)
        return 0.0

    async def run_windows(self, split: str, limit: int, windows: int, wait_budget: int) -> dict[str, object]:
        deadline = time.monotonic() + wait_budget
        history = []
        for index in range(windows):
            result = await self.run(split, limit)
            history.append({key: result[key] for key in ("stop", "window_case_reservations", "coverage")})
            if result["stop"] != "window_budget" or index == windows - 1:
                break
            remaining = sum(model["reserved_tokens_upper"] for model in self.plan(split).values())
            minimum = min(limit, remaining)
            delay = self.daily_wait(minimum)
            if delay <= 0 or delay + 0.05 > deadline - time.monotonic():
                break
            # The next pass still uses the same case claims and per-request admission.
            await asyncio.sleep(delay + 0.05)
        return {**result, "windows": history}

    async def run(self, split: str, limit: int, case_id: str | None = None) -> dict[str, object]:
        self.benchmark.verify_references()
        owner = str(uuid4())
        taken = 0
        stop = "selection_finished"
        cases = [case for case in self.benchmark.cases if (split == "all" or case.split == split)
                 and (case_id is None or case.id == case_id)]

        async def pace(request: InferenceRequest) -> float:
            wait = await self.engine.store.groq_minute_wait(estimate_reservation(request), self.engine.settings)
            if wait > 0:
                started = time.perf_counter()
                await asyncio.sleep(wait)
                return time.perf_counter() - started
            return 0.0

        # Interleave clouds so a bounded window samples each model.
        for case in sorted(cases, key=lambda item: (item.split, item.id)):
            for model in CLOUD:
                if (model, case.id) in self.completed():
                    continue
                count, estimated = reservation(model, case)
                left_requests, left_tokens = self.daily_headroom()
                if taken + estimated > limit or left_requests < count or left_tokens < estimated:
                    stop = "window_budget"
                    return self.export(stop, taken)
                if not self.claim(model, case, owner):
                    continue
                taken += estimated
                measured = None
                try:
                    task = RuntimeTask(id=case.id, steps=case.steps, simulator=case.simulator,
                                       initial_state=case.initial_state)
                    outcome = await execute(self.engine, model, task, 7, before_request=pace)
                    row = score(case, self.benchmark.reference(case.id), outcome, model)
                    blocked = any(item.source in {"provider", "engine"} and
                                  (item.category in {Category.RATE_LIMIT, Category.AUTHENTICATION, Category.PROVIDER_UNAVAILABLE}
                                   or item.recoverability == "blocked") for item in row.failures)
                    if blocked:
                        return self.export("provider_stop", taken, row)
                    measured = row
                finally:
                    self.finish(model, case, owner, measured)
        return self.export(stop, taken)

    def export(self, stop: str, reserved: int, blocked: CaseResult | None = None) -> dict[str, object]:
        completed = self.completed()
        added = [row for row, source in completed.values() if source == "phase3"]
        return {"revision": self.revision, "stop": stop, "window_case_reservations": reserved,
                "remaining": self.plan("all"),
                "coverage": {m: dict(Counter(row.split for row, _ in completed.values() if row.model == m)) for m in CLOUD},
                "phase3_models": {m: summarize([r for r in added if r.model == m]) for m in CLOUD},
                "phase3_failures": failure_statistics(added),
                "blocked": blocked.model_dump(mode="json") if blocked else None,
                "phase3_cases": [row.model_dump(mode="json") for row in added]}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", choices=("development", "held_out", "all"), default="development")
    parser.add_argument("--import-run", type=Path, action="append", default=[])
    parser.add_argument("--max-reserved-tokens", type=int, default=0)
    parser.add_argument("--case-id", help="Measure pending models for one case within the selected split.")
    parser.add_argument("--windows", type=int, choices=range(1, 8), default=1)
    parser.add_argument("--max-interwindow-wait", type=int, default=0, metavar="SECONDS")
    parser.add_argument("--export-checkpoint", action="store_true")
    args = parser.parse_args()
    async with open_engine(load_settings()) as engine:
        batch = Baselines(engine, Benchmark())
        batch.initialize(args.import_run)
        if args.case_id and (args.windows != 1 or not args.max_reserved_tokens or not any(
            c.id == args.case_id and (args.selection == "all" or c.split == args.selection)
            for c in batch.benchmark.cases
        )):
            parser.error("A case ID requires a matching split, a positive token budget, and one window.")
        if args.max_reserved_tokens < 0 or args.max_reserved_tokens > engine.settings.groq_tpd:
            parser.error("Invalid window budget.")
        if args.max_interwindow_wait < 0 or (args.windows > 1 and not args.max_reserved_tokens):
            parser.error("Multiple windows require a positive token budget and a nonnegative wait.")
        if args.max_reserved_tokens and not engine.settings.groq_enabled:
            parser.error("Cloud evaluation requires confirmed Free-plan access.")
        if args.max_reserved_tokens:
            result = (await batch.run(args.selection, args.max_reserved_tokens, args.case_id) if args.windows == 1 else
                      await batch.run_windows(args.selection, args.max_reserved_tokens,
                                              args.windows, args.max_interwindow_wait))
        elif args.export_checkpoint:
            result = batch.export("checkpoint_export", 0)
        else:
            result = {"models": batch.plan(args.selection), "daily_headroom": batch.daily_headroom()}
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())

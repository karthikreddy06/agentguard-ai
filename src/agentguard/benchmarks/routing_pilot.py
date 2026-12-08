"""Paired routing comparisons with budget plans and offline-only scoring."""

import argparse
import asyncio
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from ..config import load_settings
from ..domain import ProviderName
from ..engine import Engine, open_engine
from ..evaluation.failures import Category
from ..evaluation.faults import FaultKind
from ..evaluation.runtime import build_request, estimate_reservation
from ..evaluation.simulator import Simulator
from ..registry import GROQ_20B, POOL
from ..routing.api import History
from ..routing.contracts import Action, Limits, Policy, RoutingResult
from ..routing.executor import RequestStep, Router, wire_request
from ..routing.policies import ALWAYS, FIXED_ORDER
from .dataset import Benchmark, Case
from .scoring import CaseResult, score

DEV = ("orders-extract", "inventory-update-a", "appointments-read")
HELD = ("support-update-b", "shipments-extract")
CONTROL = (
    ("orders-extract", FaultKind.INVALID_JSON), ("inventory-update-a", FaultKind.MISSING_ARGUMENT),
    ("orders-extract", FaultKind.OUTAGE), ("inventory-update-a", FaultKind.HTTP_429),
)
RECOVERY = (Policy.RETRY, Policy.FIXED, Policy.ADAPTIVE)
LIMITS = Limits(attempts=4, input_tokens=12_000, output_tokens=512, wall_ms=30_000, workflow_steps=2)


def prepare(case: Case, scenario: FaultKind | None) -> list[RequestStep]:
    return [RequestStep(build_request(GROQ_20B, step, 7), step.policy,
                        "prompt" if scenario == FaultKind.INVALID_JSON else "native") for step in case.steps]


def runs(benchmark: Benchmark, mode: str) -> list[tuple[Policy, Case, FaultKind | None]]:
    indexes = {case.id: case for case in benchmark.cases}
    if mode == "held_out":
        return [(policy, indexes[case], None) for case in HELD for policy in RECOVERY]
    return [(policy, indexes[case], None) for case in DEV for policy in Policy] + [
        (policy, indexes[case], fault) for case, fault in CONTROL for policy in RECOVERY
    ]


def cloud_bound(policy: Policy, steps: list[RequestStep], fault: FaultKind | None) -> tuple[int, int]:
    if policy == Policy.LOCAL or fault in {FaultKind.OUTAGE, FaultKind.HTTP_429}:
        return 0, 0
    attempts = tokens = 0
    for i, step in enumerate(steps):
        variants = [wire_request(step, model, action) for model in FIXED_ORDER[:-1]
                    for action in (Action.INITIAL, Action.REPAIR, Action.SCHEMA)]
        charge = max(estimate_reservation(item) for item in variants) + (512 if i else 0)
        n = 1 if policy in ALWAYS else 2
        if i == 0 and fault is not None:
            n -= 1
        attempts += n
        tokens += n * charge
    return attempts, tokens


def stats(group: list[tuple[RoutingResult, CaseResult]]) -> dict:
    passes = sum(row.status == "pass" for _, row in group)
    attempts = [attempt for route, _ in group for attempt in route.attempts]
    recoveries = [attempt for attempt in attempts if attempt.action != Action.INITIAL]
    reports = [attempt for attempt in attempts if attempt.provider_called is True]
    inputs = [a.usage.input_tokens for a in reports if a.usage and a.usage.input_tokens is not None]
    outputs = [a.usage.output_tokens for a in reports if a.usage and a.usage.output_tokens is not None]
    estimates = [a.estimated_equivalent_usd for a in reports if a.estimated_equivalent_usd is not None]
    known_cost = sum(estimates, Decimal(0))
    effects = defaultdict(Counter)
    origins = {tag: Counter() for tag in ("natural", "injected")}
    offline = {tag: Counter() for tag in origins}
    for route, row in group:
        for initial in route.attempts:
            if initial.action != Action.INITIAL or initial.failure is None:
                continue
            category = initial.failure.category.value
            recovered = next((a for a in route.attempts if a.step == initial.step and a.action != Action.INITIAL), None)
            effects[category]["opportunities"] += 1
            effects[category]["attempted"] += int(recovered is not None)
            effects[category]["runtime_resolved"] += int(recovered is not None and recovered.failure is None)
            effects[category]["task_passed"] += int(recovered is not None and row.status == "pass")
        for attempt in route.attempts:
            if attempt.failure:
                origins[attempt.failure.origin][attempt.failure.category.value] += 1
        for failure in row.failures:
            if failure.source == "offline":
                offline[failure.origin][failure.category.value] += 1
    invalid = {Category.UNKNOWN_TOOL, Category.INVALID_TOOL_ARGUMENTS, Category.MISSING_TOOL_ARGUMENTS,
               Category.UNEXPECTED_TOOL_ARGUMENTS, Category.UNEXPECTED_TOOL_CALL}
    return {
        "tasks": len(group), "passed": passes, "provider_attempts": len(reports),
        "logical_attempts": len(attempts), "provider_attempts_per_success": len(reports) / passes if passes else None,
        "logical_attempts_per_success": len(attempts) / passes if passes else None,
        "recovery_attempts": len(recoveries), "runtime_recoveries": sum(a.failure is None for a in recoveries),
        "recovery_by_initial_failure": {k: dict(v) for k, v in effects.items()},
        "runtime_failures": {k: dict(v) for k, v in origins.items()},
        "offline_failures": {k: dict(v) for k, v in offline.items()},
        "tool_rejections": sum(item.failure is not None and item.failure.category in invalid for item in attempts),
        "unintended_changes": sum(row.unintended_side_effects for _, row in group),
        "input_tokens_reported": sum(inputs) if inputs else None,
        "output_tokens_reported": sum(outputs) if outputs else None,
        "attempts_with_missing_usage": sum(not a.usage or a.usage.input_tokens is None or a.usage.output_tokens is None for a in reports),
        "attempts_with_unknown_dispatch": sum(a.provider_called is None for a in attempts),
        "median_ms": median(route.output_latency_ms for route, _ in group) if group else None,
        "median_decision_ms": median(d.overhead_ms for route, _ in group for d in route.decisions) if group else None,
        "estimated_usd": str(known_cost) if estimates else None,
        "known_estimated_usd_per_success": str(known_cost / passes) if estimates and passes else None,
        "actual_spend_inr": str(sum((a.actual_spend_inr for a in attempts), Decimal(0))),
    }


FREEZE_FILES = tuple(Path(path) for path in (
    "src/agentguard/routing/contracts.py", "src/agentguard/routing/executor.py", "src/agentguard/routing/policies.py",
    "src/agentguard/routing/development_profile.json", "src/agentguard/benchmarks/routing_pilot.py",
    "src/agentguard/engine.py", "src/agentguard/registry.py", "src/agentguard/evaluation/failures.py",
    "src/agentguard/evaluation/validators.py", "src/agentguard/evaluation/simulator.py",
    "src/agentguard/benchmarks/data/manifest.json",
))


def freeze_state() -> dict:
    return {str(path): sha256(path.read_bytes()).hexdigest() for path in FREEZE_FILES}


async def execute_pilot(engine: Engine, benchmark: Benchmark,
                        sequence: list[tuple[Policy, Case, FaultKind | None]], limit: int) -> dict:
    history = History(engine.store)
    await history.initialize()
    benchmark.verify_references()
    records = []
    reserved = 0
    stop = "complete"
    for policy, case, fault in sequence:
        steps = prepare(case, fault)
        calls, charge = cloud_bound(policy, steps, fault)
        if reserved + charge > limit:
            stop = "window_budget"
            break
        if calls:
            quota = await engine.store.groq_budget_snapshot(engine.settings)
            if quota["paused"] or quota["day_tokens"] < charge or quota["day_requests"] < calls:
                stop = "shared_daily_budget"
                break
            wait = await engine.store.groq_minute_wait(charge, engine.settings)
            if wait:
                await asyncio.sleep(wait)
        reserved += charge
        simulator = Simulator(case.simulator, case.initial_state or {}) if case.simulator else None
        outcome = await Router(engine).run(steps, policy, LIMITS, simulator=simulator,
                                           explicit_local_tool_baseline=True, initial_model=GROQ_20B if fault else None,
                                           initial_fault=fault)
        await history.save(outcome.result)
        row = score(case, benchmark.reference(case.id), outcome.observation, steps[0].request.model)
        records.append((policy, case, fault, outcome.result, row))
        if any(attempt.failure and attempt.failure.origin == "natural" and
               (attempt.failure.category in {Category.RATE_LIMIT, Category.AUTHENTICATION}
                or attempt.failure.recoverability == "blocked" and attempt.failure.source == "provider")
               for attempt in outcome.result.attempts):
            stop = "provider_restriction"
            break
    groups = defaultdict(list)
    for policy, _, fault, route, row in records:
        groups[("controlled" if fault else "natural", policy.value)].append((route, row))
    return {
        "stop": stop, "planned_cases": len(sequence), "completed_cases": len(records), "case_reservation_upper": reserved,
        "summaries": {experiment: {p: stats(group) for (kind, p), group in groups.items() if kind == experiment}
                      for experiment in ("natural", "controlled")},
        "cases": [{"policy": policy.value, "case_id": case.id, "family": case.family, "split": case.split,
                   "fault": fault.value if fault else None, "passed": row.status == "pass",
                   "failures": [failure.model_dump(mode="json") for failure in row.failures],
                   "unintended_changes": row.unintended_side_effects,
                   "routing": route.model_dump(mode="json", exclude={"response"})}
                  for policy, case, fault, route, row in records],
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("development", "held_out"), default="development")
    parser.add_argument("--max-reserved-tokens", type=int, default=0)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--verify-freeze", type=Path)
    args = parser.parse_args()
    if args.freeze:
        args.freeze.write_text(json.dumps({"sha256": freeze_state(), "held_out_cases": HELD, "seed": 7}, indent=2) + "\n")
        return
    if args.mode == "held_out" and args.max_reserved_tokens:
        if args.verify_freeze is None or json.loads(args.verify_freeze.read_text())["sha256"] != freeze_state():
            parser.error("Held-out execution requires matching frozen policy hashes.")
    benchmark = Benchmark()
    sequence = runs(benchmark, args.mode)
    bounds = [cloud_bound(policy, prepare(case, fault), fault) for policy, case, fault in sequence]
    if args.max_reserved_tokens == 0:
        print(json.dumps({"rows": len(sequence), "cloud_attempts_upper": sum(n for n, _ in bounds),
                          "cloud_reservations_upper": sum(t for _, t in bounds)}, indent=2))
        return
    settings = load_settings()
    if not settings.groq_enabled:
        parser.error("Pilot requires confirmed Groq Free-plan access.")
    if not 0 < args.max_reserved_tokens <= settings.groq_tpd:
        parser.error("Invalid pilot window budget.")
    async with open_engine(settings) as engine:
        print(json.dumps(await execute_pilot(engine, benchmark, sequence, args.max_reserved_tokens), indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())

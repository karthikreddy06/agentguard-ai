"""Create a development-only feature and outcome dataset from routed pilots."""

import argparse
import json
import os
from pathlib import Path

from agentguard.benchmarks.dataset import Benchmark
from agentguard.registry import POOL
from agentguard.routing.contracts import RoutingResult


def build(source: Path) -> list[dict]:
    benchmark = Benchmark()
    development = {case.id: case for case in benchmark.select("development")}
    records = []
    for row in json.loads(source.read_text())["cases"]:
        case = development.get(row["case_id"])
        if case is None or row["split"] != "development" or case.family != row["family"]:
            raise ValueError("Feature export accepts verified development cases only.")
        route = RoutingResult.model_validate_json(json.dumps(row["routing"]))
        dispatched = [decision for decision in route.decisions if decision.outcome != "not_dispatched"]
        for decision, attempt in zip(dispatched, route.attempts, strict=True):
            assert decision.step == attempt.step and decision.selected_model == attempt.model
            capability = POOL[attempt.model].model
            records.append({
                "dataset_revision": benchmark.manifest["revision"], "case_id": case.id, "family": case.family,
                "split": "development", "cohort": "injected" if row["fault"] else "natural",
                "fault_scenario": row["fault"], "policy": route.policy.value, "step": decision.step,
                "model": attempt.model, "provider": capability.provider.value, "action": attempt.action.value,
                "observed_failure": decision.failure.value if decision.failure else None,
                "features": decision.features.model_dump(mode="json"),
                "outcome": {
                    "synthetic_attempt": attempt.synthetic, "runtime_valid": attempt.failure is None,
                    "task_passed": row["passed"], "provider_called": attempt.provider_called,
                    "attempt_latency_ms": attempt.elapsed_ms,
                    "provider_usage": attempt.usage.model_dump(mode="json") if attempt.usage else None,
                    "estimated_equivalent_usd": str(attempt.estimated_equivalent_usd) if attempt.estimated_equivalent_usd is not None else None,
                },
            })
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = build(args.source)
    with open(args.output, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
        out.writelines(json.dumps(row, sort_keys=True) + "\n" for row in rows)
    print(f"{len(rows)} attempt rows; {len({r['case_id'] for r in rows})} independent cases "
          f"across {len({r['family'] for r in rows})} development families.")


if __name__ == "__main__":
    main()

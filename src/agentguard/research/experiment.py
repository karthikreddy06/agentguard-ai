"""Frozen-policy replay and live-local recovery experiments."""

import argparse
import asyncio
from collections import defaultdict
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import SecretStr

from ..benchmarks.dataset import Benchmark, Case
from ..benchmarks.routing_pilot import LIMITS, RECOVERY, freeze_state
from ..benchmarks.scoring import score
from ..config import load_settings
from ..engine import open_engine
from ..evaluation.faults import FaultKind
from ..evaluation.runtime import build_request
from ..evaluation.simulator import Simulator
from ..registry import GROQ_20B, OLLAMA_LLAMA
from ..routing.contracts import Policy
from ..routing.executor import RequestStep, Router
from ..storage import SQLiteStore
from .fixtures import LIVE_ABSTENTION, LIVE_EXTRACTION, PRIOR_CLOUD_OR_ROUTED, SCRIPTS, Reply, Trial, fault_plan
from .statistics import aggregate, paired
from .store import persist

LAB_CREDENTIAL = "fixture-credential-never-transmitted"
Mode = Literal["replay", "live_local"]


class Replay:
    def __init__(self, case: Case, trial: Trial | None) -> None:
        self.case = case
        self.trial = trial
        self.calls = 0

    def reply(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        prompt = next(msg["content"] for msg in reversed(body["messages"]) if msg["role"] == "user")
        step = next(i for i, item in enumerate(self.case.steps) if item.prompt == prompt)
        response = SCRIPTS[self.case.id][step]
        self.calls += 1
        if self.calls == 1 and self.trial is not None:
            name = self.trial.name
            if name == "model_rate_limit" and model == GROQ_20B:
                return httpx.Response(429, headers={"Retry-After":"60"},
                                      json={"error":{"code":"rate_limit_exceeded","type":"tokens"}})
            if name == "schema_violation":
                response = Reply('{"unexpected":true}')
            elif name == "incorrect_tool_selection":
                registered = self.case.steps[step].tools[0]
                identifier = registered.parameters.required[0]
                response = Reply(tool=registered.name, arguments={identifier: response.arguments[identifier]})
            elif name == "unexpected_tool_call":
                tool = self.case.steps[step].tools[0]
                identifier = tool.parameters.required[0]
                response = Reply(tool=tool.name, arguments={identifier: next(iter(self.case.initial_state))})
        msg = {"content": response.content}
        if response.tool is not None:
            args = response.arguments if model == OLLAMA_LLAMA else json.dumps(response.arguments)
            msg["tool_calls"] = [{"function":{"name":response.tool,"arguments":args}}]
        if model == OLLAMA_LLAMA:
            return httpx.Response(200, json={"model":model,"message":msg,"done":True,"done_reason":"stop"})
        return httpx.Response(200, json={"model":model,"choices":[{"message":msg,"finish_reason":"stop"}]})


def no_cloud(_: httpx.Request) -> httpx.Response:
    raise AssertionError("Live-local experiment may not call Groq.")


def read_cases(benchmark: Benchmark) -> dict[str, Case]:
    selected = {case.id: case for case in benchmark.cases if case.id in SCRIPTS}
    if selected.keys() != SCRIPTS.keys():
        raise ValueError("Fixture case set disagrees with benchmark manifest.")
    if any(case.split == "held_out" and case.id in PRIOR_CLOUD_OR_ROUTED for case in selected.values()):
        raise ValueError("Previously cloud-measured or routed case in held-out cohort.")
    return selected


def schedule(cases: dict[str, Case], mode: Mode) -> list[tuple[Case, Policy, Trial | None]]:
    if mode == "live_local":
        plan = []
        for i, case_id in enumerate((*LIVE_ABSTENTION, *LIVE_EXTRACTION)):
            case = cases[case_id]
            fault = (Trial("provider_outage", "provider_unavailability", FaultKind.OUTAGE) if i % 2 == 0 else
                     Trial("provider_timeout", "provider_timeout", FaultKind.TIMEOUT))
            plan.append((case, Policy.LOCAL, None))
            plan.extend((case, policy, fault) for policy in RECOVERY)
        return plan
    plan = [(case, policy, None) for case in cases.values() for policy in Policy]
    plan.extend((case, policy, trial) for case in cases.values() for trial in fault_plan(case.id) for policy in RECOVERY)
    return plan


def detection(routing: dict, offline: list, expected: str | None) -> tuple[bool | None, str]:
    initial = next((a for a in routing["attempts"] if a["action"] == "initial"), {})
    category = initial.get("failure", {}).get("category") if initial.get("failure") else None
    if expected is None:
        return None, "clean"
    if expected == "offline_only":
        found = any(f["source"] == "offline" and f["category"] == "incorrect_tool_selection" for f in offline)
        return found and category is None, "offline"
    if expected == "budget_rejected":
        return len(routing["attempts"]) == 1 and any(
            "execution_budget" in d["rejected"].values() for d in routing["decisions"] if d["action"] == "terminate"), "runtime"
    return category == expected, "runtime"


async def one(benchmark: Benchmark, case: Case, policy: Policy, trial: Trial | None,
              mode: Mode, ollama_url: str, database: Path) -> dict:
    replay = Replay(case, trial)
    cloud_transport = httpx.MockTransport(replay.reply if mode == "replay" else no_cloud)
    local_transport = httpx.MockTransport(replay.reply) if mode == "replay" else None
    settings = load_settings(Path("/dev/null")).model_copy(update={
        "db_path":database, "groq_api_key":SecretStr(LAB_CREDENTIAL), "groq_free_plan_confirmed":True,
        "ollama_url":ollama_url,
    })
    form = "prompt" if trial and trial.name in {"schema_violation", "malformed_json"} else "native"
    steps = [RequestStep(build_request(GROQ_20B, step, 7), step.policy, form) for step in case.steps]
    limits = LIMITS.model_copy(update={"attempts":1}) if trial and trial.name == "budget_exhaustion" else LIMITS
    simulator = Simulator(case.simulator, case.initial_state or {}) if case.simulator else None
    async with open_engine(settings, groq_transport=cloud_transport, ollama_transport=local_transport) as engine:
        run = await Router(engine).run(steps, policy, limits, simulator=simulator, explicit_local_tool_baseline=True,
                                       initial_model=GROQ_20B if trial else None, initial_fault=trial.injection if trial else None)
    # Ground truth becomes available only after the router and simulator return.
    result = score(case, benchmark.reference(case.id), run.observation, GROQ_20B)
    routing = run.result.model_dump(mode="json", exclude={"response"})
    failures = [f.model_dump(mode="json") for f in result.failures]
    detected, layer = detection(routing, failures, trial.detection if trial else None)
    return {"case_id":case.id, "family":case.family, "split":case.split, "policy":policy.value,
            "scenario":trial.name if trial else "clean", "expected_detection":trial.detection if trial else None,
            "detected":detected, "detection_layer":layer, "passed":result.status == "pass",
            "checks":result.checks.model_dump(mode="json"), "unintended_changes":result.unintended_side_effects,
            "failures":failures, "routing":routing}


def summarize(rows: list[dict]) -> dict:
    groups = defaultdict(list)
    for row in rows:
        kind = "clean" if row["scenario"] == "clean" else "fault"
        groups[row["split"],kind].append(row)
    result = {}
    for (split,kind), records in groups.items():
        policies = {p:[r for r in records if r["policy"] == p] for p in sorted({r["policy"] for r in records})}
        results = {p:aggregate(items) for p,items in policies.items()}
        comparisons = {p:paired(policies[Policy.ADAPTIVE], items) for p,items in policies.items()
                       if Policy.ADAPTIVE in policies and p != Policy.ADAPTIVE}
        family = {name:{p:aggregate([row for row in items if row["family"]==name]) for p,items in policies.items()}
                  for name in sorted({row["family"] for row in records})}
        scenarios = {name:{p:aggregate([row for row in items if row["scenario"]==name]) for p,items in policies.items()}
                     for name in sorted({row["scenario"] for row in records})}
        result[f"{split}/{kind}"] = {"policies":results,"paired_adaptive_vs":comparisons,
                                     "by_family":family,"by_scenario":scenarios}
    return result


def csv_summary(path: Path, summary: dict) -> None:
    keys = ["cohort", "policy", "n", "passed", "families", "detected", "detection_eligible",
            "recoveries_attempted", "recoveries_valid", "side_effects", "logical_attempts",
            "attempts_per_success", "input_tokens_reported", "output_tokens_reported", "missing_usage",
            "known_estimated_usd", "known_estimated_usd_per_success", "actual_spend_inr",
            "latency_median_ms", "latency_p95_ms", "decision_median_ms", "decision_p95_ms"]
    with path.open("x", newline="", encoding="utf-8") as out:
        export = csv.writer(out)
        export.writerow(keys)
        for cohort, group in summary.items():
            for policy, values in group["policies"].items():
                export.writerow([cohort,policy,values["tasks"],values["passed"],values["families"],
                                 values["detection"]["observed"],values["detection"]["injected_checks"],
                                 values["recoveries"]["attempted"],values["recoveries"]["runtime_valid"],
                                 values["side_effects"],values["logical_attempts"],values["attempts_per_success"],
                                 values["reported_tokens"]["input_tokens"],values["reported_tokens"]["output_tokens"],
                                 values["missing_usage"],values["known_estimated_usd"],values["known_estimated_usd_per_success"],
                                 values["actual_spend_inr"],values["latency"]["median_ms"],values["latency"]["p95_ms"],
                                 values["decision_overhead"]["median_ms"],values["decision_overhead"]["p95_ms"]])


def write(path: Path, data: object) -> None:
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("replay","live_local"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--freeze", type=Path, default=Path("reports/phase3-policy-freeze.json"))
    args = parser.parse_args()
    frozen = json.loads(args.freeze.read_text())
    if frozen["sha256"] != freeze_state():
        parser.error("Phase 3 freeze hashes do not match.")
    benchmark = Benchmark()
    cases = read_cases(benchmark)
    plan = schedule(cases, args.mode)
    live_settings = load_settings()
    metadata = {"id":str(uuid4()),"created_at":datetime.now(timezone.utc).isoformat(),"mode":args.mode,
                "seed":7,"dataset":benchmark.manifest["id"],"dataset_revision":benchmark.manifest["revision"],
                "dataset_hashes":benchmark.manifest["derived_files"],"phase3_policy_hashes":frozen["sha256"],
                "protocol_files":{str(path):sha256(path.read_bytes()).hexdigest() for path in
                                  map(Path,("src/agentguard/research/experiment.py","src/agentguard/research/fixtures.py",
                                            "src/agentguard/research/statistics.py"))},
                "cases":[{"id":c.id,"family":c.family,"split":c.split,
                          "prior_exposure":"local_fixed_baseline_only" if c.split == "held_out" else "development",
                          "scenarios":[s.name for s in fault_plan(c.id)]} for c in cases.values()],
                "prior_cloud_or_routed_held_out":sorted(PRIOR_CLOUD_OR_ROUTED),
                "plan":[{"case_id":case.id,"policy":policy.value,"scenario":trial.name if trial else "clean"}
                        for case,policy,trial in plan]}
    args.out.mkdir(parents=True, exist_ok=True)
    write(args.out/"manifest.json",metadata)
    rows = []
    with tempfile.TemporaryDirectory(prefix="agentguard-research-") as temp:
        for i,(case,policy,trial) in enumerate(plan):
            rows.append(await one(benchmark,case,policy,trial,args.mode,live_settings.ollama_url,Path(temp)/f"{i}.sqlite3"))
    summary = summarize(rows)
    store = SQLiteStore(live_settings.db_path)
    await store.initialize()
    await asyncio.to_thread(persist,store,metadata,summary,rows)
    with (args.out/"results.jsonl").open("x",encoding="utf-8") as raw:
        raw.writelines(json.dumps(row,sort_keys=True)+"\n" for row in rows)
    write(args.out/"summary.json",summary)
    csv_summary(args.out/"comparison.csv",summary)
    print(f"{args.mode}: {len(rows)} runs, {len({row['case_id'] for row in rows})} cases, stored run {metadata['id']}.")


if __name__ == "__main__":
    asyncio.run(main())

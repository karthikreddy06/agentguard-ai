"""Validation of the frozen experimental design, statistics and baseline restart."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from agentguard.benchmarks.baseline import Baselines
from agentguard.benchmarks.dataset import Benchmark
from agentguard.benchmarks.routing_pilot import freeze_state
from agentguard.config import Settings
from agentguard.engine import open_engine
from agentguard.registry import GROQ_20B
from agentguard.research.experiment import one, read_cases, schedule
from agentguard.research.fixtures import PRIOR_CLOUD_OR_ROUTED, fault_plan
from agentguard.research.statistics import paired, summarize_latency
from agentguard.routing.contracts import Policy


def row(case: str, family: str, passed: bool) -> dict:
    return {"case_id": case, "family": family, "scenario": "fixture", "passed": passed}


def test_paired_statistics_give_each_family_equal_weight() -> None:
    left = [row(str(i), "large", True) for i in range(8)] + [row("small", "small", False)]
    right = [row(str(i), "large", False) for i in range(8)] + [row("small", "small", True)]
    result = paired(left, right + [row("extra", "elsewhere", True)])
    assert result["pairs"] == result["independent_cases"] == 9 and result["families"] == 2
    assert result["discordant"] == {"left_only": 8, "right_only": 1}
    assert result["discarded_unpaired"] == 1
    assert result["absolute_difference"] == 0 and result["relative_difference"] == 0
    assert result["bootstrap_95_interval"] is None
    for i in range(4):
        left.append(row(f"new-{i}", f"family-{i}", True))
        right.append(row(f"new-{i}", f"family-{i}", False))
    assert paired(left, right) == paired(left, right)
    assert paired(left, right)["bootstrap_95_interval"] is not None
    with pytest.raises(ValueError, match="duplicate"):
        paired(left + left[:1], right)
    assert summarize_latency(range(1, 21)) == {
        "n": 20, "median_ms": 10.5, "p95_ms": 19, "p95_small_sample": False,
    }


def test_frozen_schedule_and_provenance() -> None:
    manifest = json.loads(Path("reports/phase4-replay/manifest.json").read_text())
    cases = read_cases(Benchmark())
    assert len(cases) == 20 and len(schedule(cases, "replay")) == 347
    assert len(schedule(cases, "live_local")) == 20
    assert len({case.family for case in cases.values() if case.split == "held_out"}) == 5
    assert not {case.id for case in cases.values() if case.split == "held_out"}.intersection(PRIOR_CLOUD_OR_ROUTED)
    assert manifest["phase3_policy_hashes"] == freeze_state()
    assert all(sha256(Path(path).read_bytes()).hexdigest() == value for path, value in manifest["protocol_files"].items())


@pytest.mark.anyio
@pytest.mark.parametrize("scenario,passed", [("provider_outage", True), ("model_rate_limit", True),
                                            ("incorrect_tool_selection", False), ("budget_exhaustion", False)])
async def test_replay_fault_contract(tmp_path: Path, scenario: str, passed: bool) -> None:
    benchmark = Benchmark()
    case = read_cases(benchmark)["orders-abstain" if scenario in {"provider_outage", "model_rate_limit"}
                                else "shipments-update-b"]
    trial = next(trial for trial in fault_plan(case.id) if trial.name == scenario)
    result = await one(benchmark, case, Policy.ADAPTIVE, trial, "replay", "http://localhost:11434",
                       tmp_path / "fixture.sqlite3")
    assert result["detected"] and result["passed"] == passed and result["unintended_changes"] == 0
    assert "response" not in result["routing"]
    if scenario == "incorrect_tool_selection":
        assert result["detection_layer"] == "offline" and len(result["routing"]["attempts"]) == 1
    if scenario == "budget_exhaustion":
        assert len(result["routing"]["attempts"]) == 1


@pytest.mark.anyio
async def test_baseline_claims_resume_and_daily_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100_000
    monkeypatch.setattr("agentguard.benchmarks.baseline.time.time", lambda: now)
    async with open_engine(Settings(db_path=tmp_path / "ledger.sqlite3", groq_rpd=2, groq_tpd=6000)) as engine:
        batch = Baselines(engine, Benchmark())
        batch.initialize([Path("reports/phase2-heldout-cloud.json")])
        cloud_case = next(c for c in batch.benchmark.cases if (GROQ_20B, c.id) in batch.completed())
        assert not batch.claim(GROQ_20B, cloud_case, "already-measured")
        pending = next(c for c in batch.benchmark.cases if (GROQ_20B, c.id) not in batch.completed())
        assert batch.claim(GROQ_20B, pending, "worker-a")
        assert not batch.claim(GROQ_20B, pending, "worker-b")
        batch.finish(GROQ_20B, pending, "worker-b", None)
        assert not batch.claim(GROQ_20B, pending, "worker-b")
        batch.finish(GROQ_20B, pending, "worker-a", None)
        assert batch.claim(GROQ_20B, pending, "worker-b")
        with engine.store.connection() as db:
            db.executemany("INSERT INTO groq_reservations VALUES (?,?,?)",
                           [("one", now - 86_399, 1000), ("two", now - 86_390, 4000)])
        assert batch.daily_headroom() == (0, 1000)
        assert batch.daily_wait(2000) == 1 and batch.daily_wait(4000) == 10


@pytest.mark.anyio
async def test_multiwindow_resumes_and_stops_on_provider_restriction(tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock

    async with open_engine(Settings(db_path=tmp_path / "windows.sqlite3")) as engine:
        batch = Baselines(engine, Benchmark())
        batch.initialize([])
        window = {"stop": "window_budget", "window_case_reservations": 1000, "coverage": {}}
        stopped = {**window, "stop": "provider_stop"}
        runner = AsyncMock(side_effect=[window, stopped])
        sleep = AsyncMock()
        monkeypatch.setattr(batch, "run", runner)
        monkeypatch.setattr(batch, "daily_wait", lambda _: 0.2)
        monkeypatch.setattr("agentguard.benchmarks.baseline.asyncio.sleep", sleep)
        result = await batch.run_windows("development", 5000, 3, 1)
        assert result["stop"] == "provider_stop" and len(result["windows"]) == 2
        assert runner.await_count == 2 and sleep.await_count == 1

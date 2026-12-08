"""CPU-only descriptive and paired, family-clustered statistics."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from decimal import Decimal
import math
from random import Random
from statistics import mean, median


def summarize_latency(samples: Iterable[float]) -> dict:
    ordered = sorted(samples)
    size = len(ordered)
    return {"n": size, "median_ms": median(ordered) if size else None,
            "p95_ms": ordered[math.ceil(size * 0.95) - 1] if size else None,
            "p95_small_sample": 0 < size < 20}


def paired(left: list[dict], right: list[dict], *, seed: int = 7, samples: int = 4000) -> dict:
    def index(rows: list[dict]) -> dict:
        result = {(row["case_id"], row["scenario"]): row for row in rows}
        if len(result) != len(rows):
            raise ValueError("duplicate case/scenario pair")
        return result

    a, b = index(left), index(right)
    keys = sorted(a.keys() & b.keys())
    families = defaultdict(list)
    discordance: Counter[str] = Counter()
    for key in keys:
        if a[key]["family"] != b[key]["family"]:
            raise ValueError("pair family mismatch")
        x, y = a[key]["passed"], b[key]["passed"]
        families[a[key]["family"]].append((int(x), int(y)))
        if x != y:
            discordance["left_only" if x else "right_only"] += 1
    cluster = [(mean(x for x, _ in rows), mean(y for _, y in rows)) for _, rows in sorted(families.items())]
    low_high = None
    if len(cluster) >= 4:
        rng = Random(seed)
        draws = sorted(mean(x - y for x, y in rng.choices(cluster, k=len(cluster))) for _ in range(samples))
        low_high = [draws[int(0.025 * samples)], draws[math.ceil(0.975 * samples) - 1]]
    left_rate = mean(x for x, _ in cluster) if cluster else None
    right_rate = mean(y for _, y in cluster) if cluster else None
    return {"pairs": len(keys), "independent_cases": len({key[0] for key in keys}),
            "families": len(cluster), "discarded_unpaired": len(a.keys() ^ b.keys()),
            "left_rate_family_weighted": left_rate, "right_rate_family_weighted": right_rate,
            "absolute_difference": left_rate - right_rate if cluster else None,
            "relative_difference": (left_rate - right_rate) / right_rate if right_rate else None,
            "bootstrap_95_interval": low_high,
            "discordant": {"left_only": discordance["left_only"], "right_only": discordance["right_only"]}}


def aggregate(rows: list[dict]) -> dict:
    facts: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    checks: dict[str, Counter] = defaultdict(Counter)
    attempts, recovered, overhead = [], [], []
    for row in rows:
        facts["passed"] += row["passed"]
        facts["detected"] += row.get("detected") is True
        facts["detection_eligible"] += row.get("detected") is not None
        facts["side_effects"] += row["unintended_changes"]
        for name, value in row["checks"].items():
            if value is not None:
                checks[name]["passed"] += value
                checks[name]["n"] += 1
        for a in row["routing"]["attempts"]:
            attempts.append(a)
            if a["action"] != "initial":
                recovered.append(a)
            if a["failure"]:
                failures[a["failure"]["category"]] += 1
        overhead.extend(d["overhead_ms"] for d in row["routing"]["decisions"] if d["overhead_ms"] > 0)
    dispatched = [a for a in attempts if a["provider_called"] is True]
    usage = [a["usage"] for a in dispatched if a["usage"]]
    tokens = {key: [u[key] for u in usage if u[key] is not None] for key in ("input_tokens", "output_tokens")}
    costs = [Decimal(a["estimated_equivalent_usd"]) for a in dispatched if a["estimated_equivalent_usd"] is not None]
    return {"tasks": len(rows), "passed": facts["passed"], "families": len({r["family"] for r in rows}),
            "detection": {"observed": facts["detected"], "injected_checks": facts["detection_eligible"]},
            "recoveries": {"attempted": len(recovered), "runtime_valid": sum(not a["failure"] for a in recovered)},
            "side_effects": facts["side_effects"], "checks": {name: dict(result) for name,result in checks.items()},
            "runtime_failures": dict(failures), "logical_attempts": len(attempts), "transport_dispatches": len(dispatched),
            "attempts_per_success": len(attempts) / facts["passed"] if facts["passed"] else None,
            "reported_tokens": {name: sum(values) if values else None for name,values in tokens.items()},
            "missing_usage": sum(not a["usage"] or a["usage"]["input_tokens"] is None
                                 or a["usage"]["output_tokens"] is None for a in dispatched),
            "known_estimated_usd": str(sum(costs, Decimal(0))) if costs else None,
            "known_estimated_usd_per_success": str(sum(costs, Decimal(0)) / facts["passed"]) if costs and facts["passed"] else None,
            "actual_spend_inr": str(sum((Decimal(a["actual_spend_inr"]) for a in attempts), Decimal(0))),
            "latency": summarize_latency(r["routing"]["output_latency_ms"] for r in rows),
            "decision_overhead": summarize_latency(overhead)}

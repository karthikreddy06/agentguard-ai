# Portfolio guide

## Short description

AgentGuard AI is a local platform for measuring, routing, and recovering AI agent requests. It pairs runtime observability with pinned offline evaluation so a valid response shape, a successful recovery, and a correct workflow can each be measured independently.

## Resume bullets

- Built a FastAPI and SQLite reliability gateway with capability-aware routing, typed failures, quota guards, and seven comparable policies, integrated with a nine-module TypeScript dashboard.
- Designed a reproducible 60-case agent benchmark with isolated tool simulation and seeded fault injection. Adaptive routing and fixed fallback tied at 27/37 development and 22/32 held-out fault trials in controlled replay.
- Packaged a loopback-only Docker deployment that reuses host Ollama, added credential-free regression CI, and verified backup/restore, production browser flows, and ₹0 in provider expenditure.

## Interview explanation

A request enters the gateway and is checked against the registered model capability, quotas and limits. Provider adapters normalize outcomes, while the runtime checks shape and allowed operations. The selected policy may attempt one recovery when budget and eligibility allow it. SQLite records sanitized evidence. An offline scoring step can then compare observed results with expected tool choice, argument value, final state or abstention. The dashboard shows policy decisions and keeps operational, replay and live-local results identifiable.

| Engineering challenge | Design choice |
|---|---|
| One quota shared across processes | Reserve capacity atomically in SQLite and reuse the same ledger for working cloud runs. Resume with idempotent case IDs and leases. |
| Correct syntax with an incorrect semantic result | Keep runtime validation separate from offline truth. Measure both with separate denominators. |
| Side effects when switching models | Use fixed deterministic tools and isolated case state. Track attempts, state transitions and unintended mutations. |
| Diagnosing decisions without logging prompts | Persist trace IDs, typed outcomes, coarse task features, decisions and token/timing metadata. |
| Running on a CPU-only laptop | Reuse the existing Ollama service. Keep the frontend static in production and use one bounded API worker. |

The paired replay compares policy control flow under known failures. It did not show adaptive routing outperforming fixed fallback. Live-local recovery was 2/3 development and 0/2 held-out, with abstention failures explaining the latter. The older live cost comparison was three cases and is insufficient for general claims. Fixed cloud coverage reached 81/180 before the shared quota prevented further requests.

## Demonstration walkthrough

Open the [local Docker dashboard](http://127.0.0.1:18080/). Start with the overview, then open a recent trace to inspect latency and normalized failures. Use the playground's simulated orders or inventory workflow with a missing-argument fault, and inspect the policy decision and state change. Open Evaluations to show catalog provenance and plan a local pilot. Compare held-out fault replay with live-local evidence in the Policy comparison page. End by explaining the experimental tie and the sample-size limitations.

## Three-minute video script

| Time | On-screen action and narration |
|---|---|
| 0:00–0:25 | Show the overview. Explain which agent failures are visible at runtime and which need offline scoring. |
| 0:25–0:55 | Open a trace and its routing path. Show eligibility, rejection reasons, timing and the remaining budget. |
| 0:55–1:45 | Run simulated tool recovery. Point out the injected fault, the selected recovery and the deterministic before/after state. |
| 1:45–2:20 | Show benchmark discovery, development/held-out filtering, and the run plan. |
| 2:20–2:50 | Show the policy evidence source selector and the adaptive/fixed tie. Explain the 0/2 live-local held-out outcome and the small live pilot. |
| 2:50–3:00 | Close on the Docker architecture and the distinction between ₹0 actual spending and list-price estimates. |

## Likely interview questions

**Why SQLite?** The verified deployment is a single-user local application. Transactions support reservations and checkpoints without introducing another server. Indexes and an alternative job architecture would be driven by later load measurements.

**What causes a fallback?** Typed failures and compatibility determine the eligible actions. A malformed structured reply may be repairable. Ambiguous provider quota signals exclude that provider conservatively. A local alternate must permit the requested capabilities and safety constraints.

**Did adaptive routing win?** It tied fixed fallback in the paired experiments. Replay exercised control flow. The live samples are too small for claims about general task success or savings.

**How is leakage prevented?** Runtime execution sees public task constraints but does not load expected values. The scorer uses the reference data after execution. The benchmark manifest tracks exact sources, families and partitions.

**Can a model run arbitrary code or reveal credentials through traces?** Tool execution uses registered simulator handlers. The gateway normalizes failures and rejects credential-like payloads, and logs store metadata rather than prompt or generation content.

[Architecture](ARCHITECTURE.md) · [Final results](../reports/PHASE_6_REPORT.md) · [Reproduction](REPRODUCIBILITY.md)

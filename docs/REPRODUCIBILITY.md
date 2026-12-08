# Reproducibility and evidence

Python versions are pinned in [development requirements](../requirements/dev.txt) and [runtime requirements](../requirements/runtime.txt). The [npm lockfile](../frontend/package-lock.json) includes package integrities. Image digests are pinned in both Dockerfiles. The BFCL revision and exact source and derived hashes are in the [benchmark manifest](../src/agentguard/benchmarks/data/manifest.json). The [Phase 3 freeze](../reports/phase3-policy-freeze.json) covers the routing policy, profile, executor, and runtime checks used in the paired comparisons.

```bash
sha256sum -c reports/evidence.sha256
.venv/bin/python tools/verify_release.py --working-tree
```

The checksum list includes original baseline and feasibility evidence, the Phase 4 replay and live-local raw exports and summaries, Phase 5 screenshots/profile, and the Phase 6 sanitized baseline export. Missing telemetry remains null. Cost, usage, timings and attempts are separate properties.

## Offline replay

```bash
AGENTGUARD_DB_PATH=.agentguard/reproduction.sqlite3 .venv/bin/python -m agentguard.research.experiment \
  --mode replay --out .agentguard/independent-replay
```

The replay uses mocked provider transports and seeded faults. Compare task success, detection, failure categories and paired outcomes against [Phase 4 replay](../reports/phase4-replay/summary.json). Timing, UUIDs and operation timestamps vary between runs. The corresponding `--mode live_local` requires host Ollama and invokes actual local recovery. Replay and live-local evidence are separate.

## Recover or inspect the portable cloud checkpoint

```bash
AGENTGUARD_DB_PATH=.agentguard/baseline-review.sqlite3 .venv/bin/python -m agentguard.benchmarks.baseline \
  --selection all \
  --import-run reports/phase2-pilot.json \
  --import-run reports/phase2-heldout-cloud.json \
  --import-run reports/phase6-baseline-seed.json
```

The command above makes no provider inference calls. It recovers recorded case IDs and outcomes while leaving the actual rolling reservation ledger in the operational database. It must not be used as a fresh ledger for cloud continuation. The exact 99 pending model/case pairs are in the [Phase 6 export](../reports/phase6-baseline.json), grouped by model under `remaining.pending_case_ids`. The imported seed file uses the existing seed-7 import contract.

Resume against the original operational ledger when the provider and local quota permit. A targeted `--case-id` selects a case within the requested split. The runner retains checkpoint leases, caps reserved tokens, and stops on provider admission, authentication, unavailability or billing restrictions.

```bash
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 .venv/bin/python -m agentguard.benchmarks.baseline --selection development
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 AGENTGUARD_GROQ_FREE_PLAN_CONFIRMED=true \
  .venv/bin/python -m agentguard.benchmarks.baseline --selection development --max-reserved-tokens 5000
```

Use the Free-plan flag only after verifying account status and current budget. The bounded continuation writes case outcomes only after measurement. Failed scored pairs count as measured. A provider restriction stops a case and exports its diagnostics separately, without marking that pair complete. The Phase 6 targeted case was a development structured extraction.

## Attribution and private data

The 30 BFCL cases use the pinned upstream Apache-2.0 distribution. The project documents its adapted custom subset, license and upstream attribution in the [benchmark data directory](../src/agentguard/benchmarks/data). SQLite databases, private inputs, and credentials stay local. [Backup and restore](OPERATIONS.md#backup-and-restore) explains consistent snapshots and permission checks.

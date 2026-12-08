# AgentGuard AI

Evaluation-Driven Adaptive Routing and Reliability Platform for AI Agents.

AgentGuard provides a local API and CLI for normalized inference and SQLite execution traces. Phase 2 adds deterministic agent evaluation and a 60-task benchmark. Phase 3 adds capability-aware routing, bounded recovery, and a resumable baseline. Phase 4 adds paired policy experiments and read-only analytics. It uses Python 3.12 and Ollama on a CPU-only laptop. [Feasibility report](feasibility/FINAL_FEASIBILITY_REPORT.md) · [Phase 4 results](reports/PHASE_4_REPORT.md)

## Quick start

From the project directory, install into the existing virtual environment and start the local API.

```bash
./.venv/bin/python -m pip install -e '.[test]'
./.venv/bin/uvicorn agentguard.api:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Ollama uses the existing `llama3.2:1b` model at `http://127.0.0.1:11434`. Start the Ollama service if needed. Settings load from `.env` in the working directory, with process environment variables taking precedence. See [.env.example](.env.example) for defaults. Groq inference is gated by both `GROQ_API_KEY` and `AGENTGUARD_GROQ_FREE_PLAN_CONFIRMED=true`. Set the flag only while the organization is confirmed on the Free plan. The app uses Groq's fixed HTTPS origin and on-demand endpoint. The Ollama origin is restricted to a loopback HTTP address and receives zero credentials.

## API and CLI

| Method | Path | Result |
|---|---|---|
| `GET` | `/health` | SQLite readiness and Groq configuration status. This check generates zero provider requests. |
| `GET` | `/v1/models` | Registered model capabilities and read-only provider availability. States are `available`, `unavailable`, `disabled`, and `unknown`. |
| `POST` | `/v1/infer` | One controlled request for an explicit registered model. The result contains a trace ID, normalized response or error, reported usage, measured timing, available quota, and cost fields. |
| `GET` | `/v1/benchmarks` | Benchmark revision, split counts, and scoring mode. |
| `POST` | `/v1/evaluations/plan` | Upper estimates for request count and reserved tokens. Makes zero inference calls. |
| `POST` | `/v1/evaluations` | Starts a bounded asynchronous evaluation, returns HTTP 202 plus a run ID and budget. |
| `GET` | `/v1/evaluations/{run_id}` | Persisted status, progress, configuration, and budget. |
| `GET` | `/v1/evaluations/{run_id}/results` | Per-case outcomes and per-model metrics split by natural and injected outcomes. |
| `GET` | `/v1/evaluations/{run_id}/failures` | Failure counts grouped by origin and whether detection was runtime or offline. |
| `POST` | `/v1/infer/adaptive` | Execute one controlled routing step with an explicit policy, runtime constraints, and budget. |
| `GET` | `/v1/routing/policies` | Seven policy identifiers. |
| `GET` | `/v1/routing/models` | Declared capabilities, development observations, provider availability, and local quota headroom. |
| `GET` | `/v1/routing/history` | The latest 100 metadata-only routing executions. |
| `GET` | `/v1/routing/history/{routing_id}` | One execution's decisions, attempt accounting, and outcome. |
| `GET` | `/v1/routing/recovery` | Recovery attempt and validated-step counts for the current history window. |
| `GET` | `/v1/traces/{trace_id}` | Metadata for an underlying inference trace. |

```bash
curl -fsS http://127.0.0.1:8000/v1/infer \
  -H 'Content-Type: application/json' \
  -d '{"model":"llama3.2:1b","messages":[{"role":"user","content":"Reply with READY."}],"max_output_tokens":32}'

./.venv/bin/agentguard models
./.venv/bin/agentguard infer --model llama3.2:1b --prompt 'Reply with READY.' --max-output-tokens 32
./.venv/bin/agentguard trace <trace-id>
```

`agentguard infer --request-file path.json` accepts the same request body as the API. Use `--request-file -` to read from stdin. A generation attempt uses the requested model. Missing or unavailable models produce explicit errors. The caller can request text, an object `json_schema`, or native `tools`. The schema subset supports nested objects, arrays, strings, integers, numbers, booleans, and null. Every object declares its properties, lists them all in `required`, and sets `additionalProperties` to `false`. Tool definitions provide `name`, `description`, and object `parameters`. Ordinary inference returns validated call proposals. Evaluation can dispatch those proposals to a fixed, locally simulated workflow.

Errors distinguish request validation, provider transport and API failures, model-generated output validation, admission limits, and storage failures. Provider error details are normalized to safe messages. `tool_use_failed` and `json_validate_failed` retain their model-validation classification even when the upstream response is HTTP 400. Timeouts yield HTTP 504, unavailable models yield HTTP 404, admission limits yield HTTP 429, and validation failures yield HTTP 422. Missing telemetry is returned as `null`.

## Budget, persistence, and privacy

- `actual_spend_inr` records the application's ₹0 provider expenditure under the confirmed Free plan or local inference. `estimated_equivalent_usd` applies the public Groq list-price snapshot to reported input and output tokens and is `null` when pricing or token totals are unavailable. CPU and electricity costs are outside these fields. [Groq model prices](https://console.groq.com/docs/models)
- The default Groq limits are 20 requests/minute, 800 requests/day, 6,000 reserved tokens/minute, and 160,000 reserved tokens/day, shared across the registered Groq models in the same database. The app reserves a conservative input estimate based on request bytes and protocol overhead plus the output cap, retains reservations for dispatched requests, and increases them when reported usage is higher. Groq headers provide authoritative provider quota snapshots. HTTP 429 activates the reported cooldown or a 60-second default. A billing denial pauses Groq for 24 hours. Calls have zero automatic retries. Use the same database path for CLI and API. [Groq rate limits](https://console.groq.com/docs/rate-limits)
- Inference timeout, concurrency wait timeout, and provider concurrency are configurable. Concurrency limits apply per process. The documented one-worker API plus the SQLite-backed quota ledger supports a local deployment. Other applications using the same Groq organization consume quota outside this ledger.
- SQLite uses WAL and owner-only file permissions. Traces store request metadata and normalized measurements without prompt text, tool schemas or arguments, generated content, authorization headers, raw provider error bodies, or benchmark ground truth. Input containing the configured credential or a Groq-key-shaped string is rejected. Returned output is checked for credential leakage before delivery. Run the Phase 1 API on loopback and keep its access log disabled.

## Model pool

| Model ID | Provider | Intended use |
|---|---|---|
| `openai/gpt-oss-20b` | Groq | Primary tool-capable candidate |
| `openai/gpt-oss-120b` | Groq | Escalation candidate and comparison baseline |
| `qwen/qwen3.8-27b` | Groq | Experimental candidate |
| `llama3.2:1b` | Ollama | Local baseline and validated extraction candidate |

The capability registry records provider support and experimental tool reliability. It preserves user model selection, including explicit tests of experimental models.

## Evaluation benchmark

The shipped benchmark includes 30 pinned, non-live BFCL V4 records and 30 original deterministic workflows. It separates development and held-out sets by task family. The [manifest](src/agentguard/benchmarks/data/manifest.json) gives the exact upstream revision, selected records and checksums. The [BFCL attribution](src/agentguard/benchmarks/data/BFCL-ATTRIBUTION.txt) records the adaptations and redistribution terms, and the [Apache-2.0 license](src/agentguard/benchmarks/data/BFCL-LICENSE.txt) ships with the derived data.

Plan before enabling a live run. A `selection` is one of `pilot`, `held_out_pilot`, `development`, `held_out`, and `all`. The two pilots are six-case subsets of their respective splits. Repeat `--model` to run the same cases against multiple registered models. The default quota-wait budget is zero seconds. A nonzero budget permits pacing before a request when the shared SQLite ledger shows that capacity will become available within that time. Engine admission remains the final authority. A live cloud quota or billing restriction stops subsequent cloud cases in that run and leaves partial results available.

```bash
./.venv/bin/agentguard evaluate --selection pilot --model llama3.2:1b --plan-only
./.venv/bin/agentguard evaluate --selection pilot --model llama3.2:1b
```

The API accepts a JSON run specification such as `{"selection":"pilot","models":["llama3.2:1b"],"seed":7}`. One evaluation job runs at a time per worker, with sequential steps. A graceful shutdown interrupts active work and retains written case results. The API reports an expired running job as interrupted. A request to `/v1/evaluations/plan` returns only its quota and request estimate.

Runtime validation uses public prompts, schemas, tool registration, explicit workflow policies, and live simulator state. Offline scoring loads reference answers separately and compares typed arguments, no-call behavior, extracted values, final state, and recorded unintended mutations. BFCL requests use native tool calls with the selected scalar Python rules and are reported as adapted subset scores. Evaluation result records and endpoints omit benchmark inputs, references, and model output content. Counts refer to applicable cases, and missing reported usage is `null` with a separate missing-attempt count.

For a reproducible synthetic fault, use `--fault http_429` and a seed. Available faults include malformed JSON, invalid tool names, missing and malformed arguments, tool execution errors, provider timeouts, simulated HTTP 429, and simulated outages. `--fault-percent` sets the seeded selection fraction over eligible tasks. Simulated provider faults replace the call locally, so they consume zero provider quota.

## Routing and baseline continuation

Adaptive inference accepts the existing inference request nested under `request`, plus `policy`, `constraints`, `budget`, and optional `initial_schema_mode`. For example, `{"request":{"model":"openai/gpt-oss-20b","messages":[{"role":"user","content":"Reply with READY."}]},"policy":"failure-aware-adaptive","budget":{"attempts":2,"wall_ms":15000}}`. The four pinned policies generate at most once per failed step. Same-model retry resends the request when the provider remains eligible. Fixed-order fallback moves to the first compatible alternate. Adaptive routing uses declared capabilities, a frozen aggregate from the Phase 2 development pilot, and observable failures to choose repair, constrained regeneration, compatible switching, independent provider fallback, or termination.

The default adaptive path treats tool-dependent tasks as cloud-only. The offline always-local comparator may propose calls to an explicitly isolated, fixed simulator. Routing history keeps feature and decision metadata, with a conservative input reservation based on UTF-8 bytes and protocol allowance. The output cap is passed to the adapter. The runtime charges logical attempts, even when usage is absent, and applies the wall-clock deadline plus the shared provider quota ledger. The simulator stages a whole tool-call batch and commits it only after every operation succeeds. Completed steps retain their state during recovery.

The fixed-model baseline checkpoint reuses the same database across invocations. Its key contains the benchmark fingerprint, model, and case ID for the pinned seed-7 protocol. Import the two completed Phase 2 cloud exports once or again idempotently. The default invocation calculates pending requests and reservations. An explicit window budget starts a paced batch and writes checkpoints as cases complete. A later invocation resumes unfinished work without re-running completed rows.

```bash
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 ./.venv/bin/python -m agentguard.benchmarks.baseline \
  --selection all --import-run reports/phase2-pilot.json --import-run reports/phase2-heldout-cloud.json
./.venv/bin/python -m agentguard.benchmarks.routing_pilot --mode development
```

The routing pilot pairs same-model retry, fixed fallback, and failure-aware recovery on the same synthetic first failure and GPT-OSS 20B placement. It also runs natural development cases against all seven policies. Held-out execution requires matching policy hashes. [Frozen pilot configuration](reports/phase3-policy-freeze.json)

An opt-in baseline run can wait across rolling daily quota windows. Set `--windows` to the maximum number of batches and `--max-interwindow-wait SECONDS` to the total wait allowance. A zero allowance leaves resumption to later invocations. A provider quota, billing, authentication, or availability stop ends the current command. Use the same database path for every invocation. Schedule live execution only with the confirmed Free-plan flag, after checking the planned reservations and shared ledger headroom.

## Research replay and analytics

The Phase 4 runner verifies the frozen Phase 3 policy and benchmark checksums, then saves its fixture plan, sanitized JSONL, JSON summary, and comparison CSV. Replay uses mock transports. The live-local mode injects the initial cloud fault and uses Ollama for eligible recovery. Both have zero cloud inference calls and store separate research cohorts. Run from the project root and give each run a fresh output path.

```bash
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 ./.venv/bin/python -m agentguard.research.experiment \
  --mode replay --out .agentguard/replay-reproduction
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 ./.venv/bin/python -m agentguard.research.experiment \
  --mode live_local --out .agentguard/live-local-reproduction
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 ./.venv/bin/python tools/profile_analytics.py
```

All analytics endpoints use `GET` under `/v1/analytics`.

| Path | Data | Filters |
|---|---|---|
| `/overview`, `/models`, `/failures` | Operational inference outcomes and failures | `model`, `provider`, `outcome`, `since`, `until` |
| `/latency`, `/usage` | Operational median/p95, reported tokens, actual INR and partial equivalent USD | Same trace filters |
| `/traces` | Sanitized trace metadata | Same trace filters, `limit`, `offset` |
| `/policies`, `/recovery` | Runtime routing decisions, failures, recovery, and telemetry | `policy` |
| `/providers` | Registered capabilities, provider discovery, and gateway quota | — |
| `/benchmarks` | Fixed-model coverage and offline scores | `split=development\|held_out` |
| `/experiments` | Isolated research runs | `mode=replay\|live_local`, `limit`, `offset` |
| `/experiments/{run_id}` | Stored run summary and filtered case page | `split`, `policy`, `scenario`, `limit`, `offset` |

Timestamps are timezone-aware, with inclusive `since` and exclusive `until`. Pages default to 50 rows and allow up to 200. An experiment detail response retains its full run summary when case filters are applied. Operational success means runtime validation succeeded. Benchmark success also uses offline reference scoring. Missing usage and price estimates are represented by `null` with coverage counters.

## Tests

```bash
./.venv/bin/python -m pytest
AGENTGUARD_GROQ_FREE_PLAN_CONFIRMED=true ./.venv/bin/python -m pytest -m live -s
```

The default suite uses mocked provider responses and temporary databases. The separate live suite sends one synthetic inference request to each provider through FastAPI and verifies the trace. Its Groq case requires the explicit Free-plan flag and a configured key. The live cases use read-only discovery and tool-call proposals.

## Dashboard

The Phase 5 React dashboard uses the existing API and SQLite measurements. Use the evidence database from Phases 2–4 to see the recorded benchmark coverage, policy comparisons, and trace history. Both services bind to loopback.

```bash
AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3 ./.venv/bin/uvicorn agentguard.api:app \
  --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [the dashboard](http://127.0.0.1:5173/). For a production build, use `npm --prefix frontend run build` and `npm --prefix frontend run preview`. Vite proxies API operations to the local backend. Keep provider credentials in backend configuration. Groq inference still requires confirmed Free-plan access and the dashboard requires a separate confirmation before cloud execution. The playground's simulated workflows run with isolated mock transports and temporary state.

Browser tests use installed Google Chrome and live local services. They include one Ollama request and a synthetic evaluation in the configured database. Use a database copy if those test records should remain separate.

```bash
npm --prefix frontend test
cd frontend && node tests/capture.mjs
```

[Phase 5 report and screenshots](reports/PHASE_5_REPORT.md)

## Layout

```text
src/agentguard/
  analytics.py    Read-only operational, benchmark, and research analytics
  api.py          FastAPI routes and HTTP status mapping
  cli.py          Local models, inference, and trace commands
  config.py       Environment parsing and credential configuration
  domain.py       Request, response, error, and telemetry contracts
  engine.py       Explicit dispatch, admission, validation, and trace lifecycle
  registry.py     Approved models, capabilities, and list-price snapshot
  storage.py      SQLite traces and the shared Groq quota ledger
  providers/      Async HTTP transport and Groq / Ollama adapters
  evaluation/     Runtime validators, typed failures, fault injection, and simulator
  benchmarks/     Pinned data, offline scoring, SQLite jobs, and evaluation routes
  routing/        Deterministic policies, budgets, simulator recovery, and history
  research/       Frozen policy experiments, paired statistics, and research storage
tests/            Mocked tests and the opt-in live smoke suite
feasibility/      Original feasibility probe, report, and measurement files
tools/            Pinned benchmark derivation and analytics profiling
reports/          Phase reports and sanitized measurement exports
```

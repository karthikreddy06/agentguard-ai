# API reference

Use [Swagger UI](http://127.0.0.1:18000/docs) or the [captured OpenAPI schema](openapi.json) for exact typed request and response definitions. The examples below use the Docker API on loopback. A native installation defaults to 8000. JSON POST bodies are limited to 256 KiB. The gateway also applies model context limits, cloud admission quotas, and provider-specific concurrency. Protected requests do not become billable dispatches.
The [captured request and response examples](api-examples.json) cover all 35 supported operations. Array payloads are excerpts. To regenerate them against the populated Docker deployment, run `.venv/bin/python tools/capture_api_examples.py`. This dispatches small Ollama requests and one injected local evaluation.

## Health, inference, and history

| Method and path | Parameters or request | Response shape and purpose |
|---|---|---|
| GET `/health` | None | `{status,sqlite_ready,groq_enabled}` readiness and cloud gate |
| GET `/v1/models` | None | `ModelStatus[]`, each with `model` registry and `availability` |
| POST `/v1/infer` | `InferenceRequest` | `InferenceResult` with model, trace UUID, normalized response/error, timing, reported usage and cost |
| POST `/v1/infer/adaptive` | `AdaptiveRequest` with nested inference request, policy, runtime constraints and bounded budgets | `RoutingResult` with decisions, attempts, eligibility, route ID, response, failure and remaining budget |
| GET `/v1/routing/policies` | None | `string[]` of seven policy names |
| GET `/v1/routing/models` | None | `{development_source,models[]}` with declared capabilities, observed development results, price and availability |
| GET `/v1/routing/history` | None | `RoutingResult[]` for up to 100 recent metadata-only routes |
| GET `/v1/routing/history/{routing_id}` | Routing UUID | A metadata-only `RoutingResult` or 404 |
| GET `/v1/routing/recovery` | None | `{window_executions,recovery_attempts,successful_steps}` for the routing history window |
| GET `/v1/traces/{trace_id}` | Trace UUID | `Trace` with timestamps, status, latency, usage, quota and sanitized failure, or 404 |

An `InferenceRequest` selects a registered `model` and includes `messages` with at least one user role. Optional fields include seed, temperature, maximum output tokens, and a strict object `json_schema` or native `tools`. Infer responses carry `response.content`, `response.structured`, or validated tool-call proposals. An adaptive request nests the same contract and adds budgets for attempts, workflow steps, recovery, wall time and token reservations. Direct inference does not execute arbitrary tools.

```bash
base=http://127.0.0.1:18000
curl -fsS "$base/health"
curl -fsS "$base/v1/routing/models"
curl -fsS "$base/v1/infer" -H 'Content-Type: application/json' --data \
  '{"model":"llama3.2:1b","messages":[{"role":"user","content":"Reply with READY."}],"max_output_tokens":32}'
curl -fsS "$base/v1/infer/adaptive" -H 'Content-Type: application/json' --data \
  '{"request":{"model":"llama3.2:1b","messages":[{"role":"user","content":"Reply with READY."}],"max_output_tokens":32},"policy":"always-local","budget":{"attempts":1,"wall_ms":15000}}'
```

Readiness example when Docker is in default local mode.

```json
{"status":"ok","sqlite_ready":true,"groq_enabled":false}
```

The inference JSON also includes nullable usage, quota and cost estimates. Read the trace or routing ID returned by a live request to inspect a stored record.

## Evaluation

| Method and path | Parameters or request | Response shape and purpose |
|---|---|---|
| GET `/v1/benchmarks` | None | `{benchmarks[]}` with benchmark ID, case count, split counts, pinned revision and scoring |
| POST `/v1/evaluations/plan` | `RunConfig` | `Budget` with case count, upper request counts and provider token reservations |
| POST `/v1/evaluations` | `RunConfig` | HTTP 202 and persisted `Run` |
| GET `/v1/evaluations/{run_id}` | Run UUID | `Run` with configuration, state, budget, progress and note |
| GET `/v1/evaluations/{run_id}/results` | Run UUID | `{models,failure_statistics,cases[]}`, with offline outcomes and telemetry |
| GET `/v1/evaluations/{run_id}/failures` | Run UUID | `{natural,injected}` summaries of runtime and offline failure counts |

`RunConfig` includes the benchmark, selection, model list, seed, optional typed fault plan, optional policy and cloud consent. Selection supports `pilot`, `held_out_pilot`, `development`, `held_out`, and `all`. A routed job requires one model and a pilot. The job API accepts one active evaluation per worker. A repeated launch while another runs returns 429. A zero quota-wait budget avoids pacing waits.

```bash
curl -fsS http://127.0.0.1:18000/v1/evaluations/plan \
  -H 'Content-Type: application/json' --data '{"selection":"pilot","models":["llama3.2:1b"],"seed":7}'
```

A successful plan includes integer fields `cases`, `attempts_upper_bound`, `cloud_attempts_upper_bound`, `cloud_reserved_tokens_upper_bound`, `local_attempts_upper_bound`, `local_reserved_tokens_upper_bound`, `cloud_selection_tpm` and `cloud_selection_tpd`. A `CaseResult` includes a task ID, model, split, pass/fail/skip state, failure list, checks, usage, and any unintended effects. It omits expected answers.

## Analytics

All paths below are GET under `/v1/analytics`. Trace filters are `model`, `provider`, `outcome`, `since` and `until`. Time arguments are ISO 8601 with offsets. Pagination uses `limit` (up to 200) and `offset`. Optional values use JSON null when unreported.

| Suffix | Query | Response |
|---|---|---|
| `/overview` | Trace filters | Counts, status breakdown, provider attempts, latency, reported tokens, coverage and cost |
| `/latency` | Trace filters | `{trace_latency,provider_latency}`, with sample counts, median, p95 and small-sample indicators |
| `/usage` | Trace filters | Provider attempts, reported input/output tokens and missing counts, actual INR and known estimated USD |
| `/models` | Trace filters | Model ID to trace aggregate mapping |
| `/policies` | Optional `policy` | Policy to routing aggregate mapping |
| `/failures` | Trace filters | `{source,categories}` |
| `/recovery` | Optional `policy` | Routing aggregates with runtime successes, attempts, categories and recovery denominators |
| `/providers` | None | `{models,groq_gateway_quota}` |
| `/traces` | Trace filters and page | `{items,total,limit,offset}` of sanitized traces |
| `/benchmarks` | Optional `split` | `{benchmark,split,models}` with coverage and outcome counts |
| `/experiments` | Optional `mode`, page | Paged research run metadata |
| `/experiments/{run_id}` | UUID with optional split, policy, scenario, injection flag, case search and page | Run metadata and summary, plus paged sanitized trial rows |

```bash
curl -fsS 'http://127.0.0.1:18000/v1/analytics/benchmarks?split=held_out'
curl -fsS 'http://127.0.0.1:18000/v1/analytics/traces?provider=ollama&limit=3'
```

A trace page with no matching records has the shape `{"items":[],"total":0,"limit":3,"offset":0}`. Counts are scoped to the selected cohort and filters. Stored replay costs remain unknown, even with zero actual expenditure.

## Dashboard and sandbox

All paths below use the `/v1/dashboard` prefix.

| Method and suffix | Parameters or request | Response shape and purpose |
|---|---|---|
| GET `/traces` | Trace filters plus UUID substring `q`, policy, failed flag, failure category, and page | Paged trace rows containing trace, routing ID and outcome, validation, policy and recovery count |
| GET `/trend` | Trace filters and hour/day bucket | `{days,model_failures}`, with observed request and failure counts |
| GET `/benchmark-tasks` | Optional split | `{items[]}` of case IDs, split, families, origin and step counts |
| GET `/evaluation-runs` | Page | Paged run metadata |
| GET `/historical-pilot` | None | `{available,policies,source}` showing separately identified historical natural-run aggregates |
| POST `/playground` | `Play` with mode, nested request, policy/budgets and explicit `allow_cloud` when applicable | `{mode,result}`, where result is inference telemetry or a routing result |
| POST `/sandbox` | `Sandbox` family, format, fault, policy and budgets | `{mode,result,live_provider_calls,initial_state,final_state,mutations}` from isolated mocks |

```bash
curl -fsS http://127.0.0.1:18000/v1/dashboard/sandbox \
  -H 'Content-Type: application/json' --data '{"family":"orders","format":"workflow","fault":"missing_argument"}'
```

The sandbox returns `"mode":"simulated"` and `"live_provider_calls":0`. Its workflow state uses fixed simulated identifiers. Playground inference failures can be returned in the nested result with HTTP 200, so clients should inspect `result.status`.

## Python client and errors

```python
import httpx

with httpx.Client(base_url="http://127.0.0.1:18000", timeout=20) as client:
    health = client.get("/health")
    health.raise_for_status()
    body = {"model": "llama3.2:1b", "messages": [{"role": "user", "content": "Reply with READY."}]}
    result = client.post("/v1/infer", json=body)
    result.raise_for_status()
    trace_id = result.json()["trace_id"]
    trace = client.get(f"/v1/traces/{trace_id}")
    trace.raise_for_status()
    print(trace.json()["outcome"])
```

Domain failures use `{"error":{"kind":"request","code":"request_too_large","message":"Request exceeds the body limit.","upstream_status":null}}` or the corresponding safe failure. Some endpoint errors use `{"detail":"..."}`. Codes include 400 for invalid Host/length, 403 for absent cloud consent in the playground, 404 for missing IDs or unavailable models, 413 for size, 422 for invalid schema or output, 429 for admission/quota or an active evaluation, 502/503 for provider or service failures, and 504 for timeout. The nginx body limit can return an HTML 413 before the API sees the request.

Groq is disabled in default Docker mode. The Free-plan overlay uses the same provider reservation ledger as the native backend when pointed at the same operational file. Provider rejection, quota pause, billing stop and body validation do not bypass the dispatch controls. Swagger and the machine-readable schema are available at `/docs` and `/openapi.json`. The generated schema includes parameter constraints and Pydantic contracts. Dictionary-backed responses are described by the tables above.

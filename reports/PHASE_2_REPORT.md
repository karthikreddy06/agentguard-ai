# AgentGuard AI — Phase 2 report

**8 December 2026 · India Standard Time**

## Implementation summary

Phase 2 adds deterministic runtime validation, typed failure reporting, simulated tool execution, reproducible fault injection, and an offline benchmark scorer. It runs through the existing asynchronous Groq and Ollama adapters and SQLite admission ledger. Evaluation uses explicit model selection and deterministic workflow steps. Recovery or model switching would change the experiment and belongs to Phase 3.

## Architecture and files

| Area | Files | Responsibility |
|---|---|---|
| Runtime evaluation | [evaluation](../src/agentguard/evaluation), including [validators.py](../src/agentguard/evaluation/validators.py), [failures.py](../src/agentguard/evaluation/failures.py), [runtime.py](../src/agentguard/evaluation/runtime.py), [simulator.py](../src/agentguard/evaluation/simulator.py), and [faults.py](../src/agentguard/evaluation/faults.py) | Validate public inputs and model outputs, run fixed mock tools, and produce sanitized observations. |
| Benchmark and persistence | [dataset.py](../src/agentguard/benchmarks/dataset.py), [scoring.py](../src/agentguard/benchmarks/scoring.py), [jobs.py](../src/agentguard/benchmarks/jobs.py), and [evaluation routes](../src/agentguard/benchmarks/api.py) | Check dataset hashes, score observations against private references, and persist jobs and per-case results. |
| Core integration | [api.py](../src/agentguard/api.py), [cli.py](../src/agentguard/cli.py), [engine.py](../src/agentguard/engine.py), [storage.py](../src/agentguard/storage.py), and [provider normalization](../src/agentguard/providers/base.py) | Extend the Phase 1 API and CLI, reuse provider transport and quota admission, and preserve Phase 1 error contracts. |
| Data and packaging | [Benchmark manifest](../src/agentguard/benchmarks/data/manifest.json), [BFCL attribution](../src/agentguard/benchmarks/data/BFCL-ATTRIBUTION.txt), [derivation script](../tools/prepare_benchmark.py), [README](../README.md), and [package configuration](../pyproject.toml) | Package the immutable case set and scoring references with source and redistribution records. |
| Verification | [Validator and scorer tests](../tests/test_evaluation.py), [evaluation API tests](../tests/test_benchmark_api.py), [Phase 1 tests](../tests/test_core.py), [live tests](../tests/test_live.py), and [test configuration](../tests/conftest.py) | Exercise the runtime, offline labels, provider protection, persistence, API compatibility, and live providers. |

Runtime validators check JSON syntax, duplicate keys, the supported schema, required fields and exact types, permitted tool names, missing and extra arguments, known abstention and required-call policies, exact-text instructions, and workflow constraints. Only the offline scorer sees reference values and final-state expectations. Its inputs are separately packaged and verified when an evaluation run starts. A test changes the offline answer and verifies that the provider receives the exact same request and the simulator executes the exact same action.

The simulator allocates a fresh state per case, exposes fixed registered operations, validates every call before dispatch, and records actual mutations. It supports snapshot, reset, and idempotent replay by operation key. Its constraints include nonnegative inventory, appointment collisions, and terminal order and shipment states. A semantically wrong but well-formed call can change the wrong simulated record. Offline scoring detects that effect by comparing the resulting state and mutation log with the reference. Tool execution stays in memory.

## Benchmark composition and provenance

| Source | Development | Held-out | Total |
|---|---:|---:|---:|
| BFCL V4 non-live native-tool subset | 18 | 12 | 30 |
| Original deterministic workflows | 18 | 12 | 30 |
| **Total** | **36** | **24** | **60** |

- **BFCL.** The subset contains 12 Simple Python, 10 Multiple Python, and 8 non-live Irrelevance cases. Positive rows require exactly one native call with the correct function, required keys, scalar types, and one of the upstream accepted values for each argument. The adapter converts dotted names to underscores and maps Python float to JSON Schema number. It preserves upstream string normalization and integer-to-float compatibility. I compared 220 representative output variants across all 22 positive cases against the pinned official checker. All matched. The eight irrelevance cases use the expected no-call criterion, with a successful, parseable response required for local scoring. Provider or parser failures receive no abstention credit. These are **adapted AgentGuard subset scores**, separate from the BFCL leaderboard. [BFCL leaderboard and methodology](https://gorilla.cs.berkeley.edu/leaderboard.html) · [Pinned official checker](https://github.com/ShishirPatil/gorilla/blob/58f57e9124ea981403792dd51e00a6577e621fae/berkeley-function-call-leaderboard/bfcl_eval/eval_checker/ast_eval/ast_checker.py)
- **Provenance and redistribution.** The upstream Git revision is `58f57e9124ea981403792dd51e00a6577e621fae`. The manifest records the exact source URLs, file hashes, selected case IDs, source-line hashes, adapted file hashes, and scoring mode. The upstream data README identifies Apache-2.0. The distribution includes the upstream license, attribution, and a description of the adaptations. The contents of the generated assets reproduced byte for byte from the pinned inputs. [Pinned data README](https://github.com/ShishirPatil/gorilla/blob/58f57e9124ea981403792dd51e00a6577e621fae/berkeley-function-call-leaderboard/bfcl_eval/data/README.md) · [Shipped license](../src/agentguard/benchmarks/data/BFCL-LICENSE.txt) · [Provenance manifest](../src/agentguard/benchmarks/data/manifest.json)
- **Original workflows.** Six cases each cover orders, inventory, appointments, support, and shipments. Each family has two distinct updates, a lookup, structured extraction, an abstention case, and a two-step read-then-write task. Orders, inventory, and appointments are development families. Support and shipments are held out. BFCL arts and history, sports, and travel families are held out. Its mathematics, physics, finance, text analysis, and weather families are development. The two six-case pilots are drawn from their respective splits.

## Failure taxonomy

| Scope | Categories | Source and recoverability |
|---|---|---|
| Runtime output | Malformed JSON, schema violation, unknown tool, invalid tool arguments, missing tool arguments, unexpected tool arguments | Model output, with local detection or a provider-reported model validation signal. Possible recovery. |
| Runtime policy | Unexpected tool call, missing required tool call, instruction violation, workflow constraint violation | Model or simulator. Missing-call diagnosis requires an explicit runtime requirement. Possible recovery. |
| Tool execution | Tool execution failure | Simulator. Possible recovery. |
| Provider and admission | Provider timeout, provider unavailability, rate-limit exhaustion, authentication failure, unknown failure | Provider or engine admission. Authentication and disabled or billing-restricted providers block the current path. Unknown failure has unknown recoverability. |
| Offline correctness | Incorrect tool selection, incorrect argument values, task incorrect, final state mismatch, unintended state change | Offline comparison with the reference. Unintended state changes are critical. |

Each event carries a category, severity, source, recoverability, sanitized diagnostic, natural or injected origin, and a provider status when one exists. Recoverability describes the observed condition for future experiments. There is no recovery attempt in Phase 2.

Fault plans select cases via a stable hash of the seed, scenario, and case ID. A selected fault applies at the first eligible step. Malformed JSON, unknown tools, missing arguments, malformed arguments, and simulated timeouts, HTTP 429s, and outages replace the response in-process. A tool execution fault occurs before mutation. Simulated provider failures create no actual provider requests. Natural and injected failures have separate counters.

## Execution budget and measurement rules

| Planned selection | Case/model rows | Cloud request upper bound | Cloud reserved-token upper estimate | Local request upper bound |
|---|---:|---:|---:|---:|
| Development pilot, four models | 24 | 21 | 28,805 | 7 |
| Held-out pilot, three cloud models | 18 | 21 | 30,335 | 0 |
| Full benchmark, Llama 1B only | 60 | 0 | 0 | 65 |
| Full benchmark, all four models | 240 | 195 | 277,093 | 65 |

The preflight combines serialized input bytes, output ceilings, and protocol allowance. It also reserves extra room for tool feedback at the second step. It is a budget estimate rather than tokenizer usage. The full cloud estimate exceeds the configured 160,000-token daily ledger, so the live comparison used two fixed six-case samples and kept the full local run separate. The evaluator paced cloud admissions against the 6,000-token rolling minute limit, checked existing reservations before dispatch, and retained Phase 1's atomic quota guard. It did not use any paid tier. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Groq list pricing](https://console.groq.com/docs/models)

A case passes when all applicable reference checks pass and the runtime reports no failure. For multi-step cases, all relevant steps must pass a metric before that case earns credit. An absent required accepted output fails the relevant case check. Final-state correctness is scored independently of task success. Latency covers the case end to end, including engine, simulator, and persistence work inside the case boundary, with deliberate quota pacing excluded. Usage figures sum provider-reported tokens. Missing observations remain unknown and have a separate count. Actual expenditure is in INR. Estimated equivalent USD uses catalog unit prices and reported usage only.

## Actual comparison and failure distribution

All values in the following tables are measured. Each cross-model pilot compares the same six cases. The held-out Llama rows come from the matching cases in the full local run. Its held-out median is therefore measured in the longer local run.

| Selection | Model | Task success | Tool selection | Typed arguments | Schema compliance | Abstention | Final state | Unintended changes |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Development pilot | Llama 3.2 1B | 2/6 (33%) | 1/4 | 1/4 | 1/1 | 0/1 | 1/3 | 0 |
| Development pilot | GPT-OSS 20B | 6/6 (100%) | 4/4 | 4/4 | 1/1 | 1/1 | 3/3 | 0 |
| Development pilot | GPT-OSS 120B | 6/6 (100%) | 4/4 | 4/4 | 1/1 | 1/1 | 3/3 | 0 |
| Development pilot | Qwen 3.8 27B | 3/6 (50%) | 1/4 | 1/4 | 1/1 | 1/1 | 2/3 | 0 |
| Held-out pilot | Llama 3.2 1B | 3/6 (50%) | 2/4 | 2/4 | 1/1 | 0/1 | 2/3 | 0 |
| Held-out pilot | GPT-OSS 20B | 5/6 (83%) | 4/4 | 4/4 | 1/1 | 0/1 | 3/3 | 0 |
| Held-out pilot | GPT-OSS 120B | 5/6 (83%) | 4/4 | 4/4 | 1/1 | 0/1 | 3/3 | 0 |
| Held-out pilot | Qwen 3.8 27B | 3/6 (50%) | 2/4 | 2/4 | 1/1 | 0/1 | 2/3 | 0 |
| Full local run | Llama 3.2 1B | 25/60 (42%) | 20/42 | 20/42 | 5/5 | 0/13 | 22/30 | 0 |

| Selection | Model | Median case latency | Provider attempts | Reported input / output tokens | Attempts missing usage | Estimated equivalent USD |
|---|---|---:|---:|---:|---:|---:|
| Development pilot | Llama 3.2 1B | 4,889 ms | 6 | 1,199 / 224 | 0 | — |
| Development pilot | GPT-OSS 20B | 505 ms | 7 | 1,343 / 363 | 0 | 0.00035899 |
| Development pilot | GPT-OSS 120B | 609 ms | 7 | 1,343 / 399 | 0 | 0.00072648 |
| Development pilot | Qwen 3.8 27B | 294 ms | 6 | 813 / 124 | 3 | 0.0011464 |
| Held-out pilot | Llama 3.2 1B | 4,473 ms | 6 | 1,276 / 199 | 0 | — |
| Held-out pilot | GPT-OSS 20B | 504 ms | 7 | 1,397 / 324 | 0 | 0.00035413 |
| Held-out pilot | GPT-OSS 120B | 537 ms | 7 | 1,397 / 387 | 0 | 0.00073578 |
| Held-out pilot | Qwen 3.8 27B | 352 ms | 7 | 1,466 / 134 | 3 | 0.0017088 |
| Full local run | Llama 3.2 1B | 4,033 ms | 62 | 13,880 / 2,589 | 0 | — |

The Phase 2 benchmark runs recorded **41 actual cloud inference requests** and **54,969 reserved tokens** in the shared test database. The separate Phase 1 live regression added one cloud inference request. Actual benchmark expenditure was **₹0**. The sum of known cloud catalog estimates was **USD 0.00503058**. The estimate omits attempts whose provider response lacked usage.

| Cloud model | Last observed requests/day remaining | Last observed tokens/min remaining |
|---|---:|---:|
| GPT-OSS 20B | 987 | 7,351 |
| GPT-OSS 120B | 988 | 7,514 |
| Qwen 3.8 27B | 990 | 7,027 |

| Selection | Origin | Runtime failure counts | Offline failure counts |
|---|---|---|---|
| Development pilot | natural | `invalid_tool_arguments` × 4 · `missing_tool_arguments` × 3 | `final_state_mismatch` × 3 |
| Cloud held-out pilot | natural | `invalid_tool_arguments` × 3 | `final_state_mismatch` × 1 · `unexpected_tool_call` × 2 |
| Full local run | natural | `invalid_tool_arguments` × 7 · `missing_tool_arguments` × 21 · `unexpected_tool_arguments` × 1 · `unexpected_tool_call` × 2 | `final_state_mismatch` × 8 · `unexpected_tool_call` × 4 |
| Injected HTTP 429 pilot | injected | `rate_limit_exhaustion` × 6 | `final_state_mismatch` × 2 |

### Full local coverage

| Partition | Passed | Evaluated | Reported provider attempts |
|---|---:|---:|---:|
| development / bfcl | 7 | 18 | 18 |
| development / original | 7 | 18 | 19 |
| held_out / bfcl | 3 | 12 | 12 |
| held_out / original | 8 | 12 | 13 |

The standalone fault run injected six HTTP 429 responses and used zero provider calls. Offline final-state mismatches are separate consequences of blocked progress. Multiple failure labels can belong to the same case.

The measurement exports retain per-case latency, typed failures, normalized quota, usage, cost, and trace IDs. The exports and SQLite store carry neither raw model output nor reference answers.

- [Development pilot](phase2-pilot.json) · `b6d0bfbc-15b6-4cea-8c50-e5e459897689` · completed · 24 case/model rows
- [Cloud held-out pilot](phase2-heldout-cloud.json) · `5aa978e4-1971-4ce1-96c9-4d7a9a916030` · completed · 18 case/model rows
- [Full local run](phase2-local-full.json) · `733d5495-bc9e-46ab-836d-872eaceb5326` · completed · 60 case/model rows
- [Injected HTTP 429 pilot](phase2-injected-429.json) · `2374e515-b0da-4676-9b84-e39004490fa1` · completed · 6 case/model rows

### Interpretation

Both GPT-OSS models passed **11/12** across the two samples. Both missed held-out `bfcl-irrelevance_226`, which asks London’s time zone while exposing a local-time lookup tool. The pinned reference requires abstention. That shared error deserves an explicit check in Phase 3 because the available tool is semantically related to the request. Qwen passed **6/12**, with six model-validation failures lacking token usage. Llama passed **25/60** on the complete benchmark. It satisfied the JSON schema on all five extraction cases and passed zero of the thirteen abstention cases. Its dominant diagnostic was missing tool arguments. Zero unintended mutations were observed in the measured runs. The deliberately wrong-record test generated one mutation and verified that offline scoring caught it.

## Tests and resource consumption

| Check | Actual result |
|---|---|
| Phase 1 and Phase 2 mocked regression suite | **58 passed**, 2 live tests deselected. Covered validators, exact types, failure classification, simulator isolation and reset, invalid call rejection, idempotency, all eight fault types, scorer isolation, applied quota and cancellation, API contracts, and credential protection. |
| Opt-in live regression suite | **2 passed** with one synthetic inference per provider. Ollama returned HTTP 200 with valid JSON in **680.6 ms** and 36 input / 6 output tokens. Groq returned HTTP 200 with the expected native tool call in **496.0 ms** and 141 input / 41 output tokens. Both traces persisted. |
| HTTP smoke | Uvicorn served health, benchmark discovery, planning, and the persisted evaluation status, results, and failure statistics over loopback. |
| Reproducibility | Regenerated case inputs, references, manifest, and license matched the packaged bytes. The 220 pinned checker comparisons agreed. A standalone wheel contained all five benchmark data and attribution assets. |
| Dependencies and warning | `pip check` passed. Tests now use HTTPX ASGI transport and explicit lifespan management with the existing asyncio backend, which removed the Starlette test-client deprecation warning. |

| Measurement | Observed result |
|---|---|
| Development pilot wall time and process peak RSS | 273.21 s and 48,540 KiB |
| Cloud held-out pilot wall time and process peak RSS | 302.63 s and 49,140 KiB |
| Full local run wall time and process peak RSS | 276.62 s and 47,064 KiB |
| Uvicorn process peak RSS during the read-only smoke | 56,052 KiB |
| Mocked and live regression process peak RSS | 70,920 KiB and 68,432 KiB, respectively |
| Ollama runtime model allocation | 1,523,497,041 bytes, about 1.42 GiB, with zero GPU allocation |
| SQLite evaluation and trace database | 253,952 bytes, or 248 KiB, after the recorded benchmark runs |

Run wall times include deliberate pacing and setup. Model response timings in the comparison tables exclude pacing. Process RSS figures exclude the separate Ollama daemon and hosted Groq infrastructure.

## API endpoints

| Method | Endpoint | Behavior |
|---|---|---|
| GET | `/v1/benchmarks` | Benchmark identity, revision, scoring label, and split sizes |
| POST | `/v1/evaluations/plan` | Preflight request and reserved-token estimate with zero generation calls |
| POST | `/v1/evaluations` | Accepts a bounded asynchronous run and returns HTTP 202 |
| GET | `/v1/evaluations/{run_id}` | Run configuration, budget, progress, and terminal or interrupted status |
| GET | `/v1/evaluations/{run_id}/results` | Case metrics, quota, spend, and grouped model results |
| GET | `/v1/evaluations/{run_id}/failures` | Natural and injected failure counts grouped by runtime and offline detection |
| GET / POST | `/health`, `/v1/models`, `/v1/infer` | Existing Phase 1 routes and response behavior |

The API bounds jobs to one active run per worker, with sequential evaluation steps. The shared ledger enforces atomic admission regardless of entry point. Real provider quota or billing failures stop subsequent cloud cases in the run. A partially executed job preserves its completed results.

## Security verification

- The actual Groq key stayed in the existing ignored, owner-only credential file. The Phase 2 exports and SQLite database use owner-only permissions. All 49 proposed files and the SQLite database passed the configured-key and common credential-pattern scans.
- Runtime modules import neither the benchmark dataset nor the offline scorer. The runtime receives only public case inputs. A captured-request test confirms that changing a reference cannot change what the provider receives. The evaluation endpoints expose metadata and scores, and raw upstream diagnostics are replaced by fixed messages.
- Each original workflow starts with isolated local data. Every simulator action is a fixed handler with schema validation and workflow checks. The benchmark dispatches no BFCL calls to external tools.
- All five original feasibility artifacts matched their pre-change SHA-256 values. Git remains on the uncommitted local branch, with the requested origin configured and an empty index.

## Remaining coverage and Phase 3 recommendations

The local model completed all 60 tasks. Each cloud model completed 12 distinct cases across both pilots. **48 cases per cloud model, 144 case/model rows in total, remain unmeasured.** The remaining cloud selection has an estimated upper budget of **153 requests and 217,953 reserved tokens**, so it should be partitioned across quota windows. The pilots establish specific behaviors and leave population accuracy, tail latency, and comparative gains from routing open. Public BFCL exposure also limits what can be claimed about training-set contamination.

The current runner supports one or two scheduled steps per case and metadata-only persisted results. A long-horizon agent integration, independent rescoring of historical provider outputs, and recovery improvements remain outside the measured work. Git author identity is still unset for the eventual first commit.

For Phase 3, use GPT-OSS 20B and 120B as the initial tool-capable pair, retain Qwen as a fast experimental reference, and restrict Llama’s offline role to workflows where its output can be validated. Finish the cloud baseline across quota windows before using the dataset for policy selection. Compare always-one-model, same-model retry, fixed fallback, and typed failure-aware choices on paired cases under one common budget. Preserve the family split and keep injected faults separate from naturally observed provider and model failures. Add a fresh abstention group before tuning the policy against the observed held-out error.

**Phase 2 implementation and verification are complete. Development of Phase 3 awaits approval.**

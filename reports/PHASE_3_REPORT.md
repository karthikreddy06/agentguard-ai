# AgentGuard AI — Phase 3 report

**8 December 2026 · India Standard Time**

## Implementation

Phase 3 adds deterministic routing, bounded recovery, an idempotent baseline checkpoint, and a paired policy pilot. The underlying inference engine still uses the Phase 1 provider adapters, SQLite traces, and atomic admission checks. Phase 2 runtime validators and the fixed local simulator provide observable failure signals. The separate benchmark scorer evaluates outputs and final states after execution.

| Component | Files and responsibilities |
|---|---|
| Routing contracts and model profile | [contracts.py](../src/agentguard/routing/contracts.py), [development profile](../src/agentguard/routing/development_profile.json). Request modes, limits, normalized decisions and attempts, and observations from the same six Phase 2 development cases per model. |
| Deterministic analysis and policy selection | [policies.py](../src/agentguard/routing/policies.py). Extracts task type, format, tool requirements, tool count, schema size and depth, input size, explicit constraints, and remaining budgets without an additional model call. |
| Recovery and simulated transactions | [executor.py](../src/agentguard/routing/executor.py). Confirms model compatibility, enforces limits, validates every output, and stages simulated tool batches atomically. |
| API and persistence | [routing API](../src/agentguard/routing/api.py), [FastAPI lifespan](../src/agentguard/api.py), [core execution](../src/agentguard/engine.py), [SQLite](../src/agentguard/storage.py). Adds metadata-only history, model diagnostics, recovery statistics, and underlying trace lookup. |
| Evaluation | [resumable baseline](../src/agentguard/benchmarks/baseline.py), [paired routing pilot](../src/agentguard/benchmarks/routing_pilot.py), [feature export](../tools/build_routing_features.py). Collects fixed-model and policy results and isolates offline outcomes from policy inputs. |
| Verification and setup | [test suite](../tests/test_routing.py), [README](../README.md), [package configuration](../pyproject.toml). Exercises policy eligibility, budgets, state, API contracts, seed-7 checkpoint behavior, and comparison invariants. |

The model registry view separates declared capabilities and price assumptions from Phase 2 development observations, live catalog availability, and shared local quota headroom. Each route uses configured provider availability and records exclusions learned during that execution. Development ranking orders by observed task pass fraction, median latency, and a deterministic model order. Neither the router nor its runtime validators import benchmark modules. Held-out results do not change the policy or profile. [Frozen policy hashes](phase3-policy-freeze.json) · [Groq model catalog](https://console.groq.com/docs/models)

The budget admits a limited number of workflow steps, total logical attempts, and at most one recovery attempt per failed step. It checks input reservations, caps completion tokens on each provider request, and reserves output capacity across attempts. Input admission uses a conservative serialized UTF-8 estimate plus protocol allowance because these endpoints lack an exact client-side input-token cap. A provider-reported overrun withholds the output and prevents subsequent dispatch. Unreported usage stays unknown in measurements. A deadline bounds provider inference, with tracing and cancellation cleanup potentially finishing just after the deadline. Synthetic faults consume logical attempts and budget reservations while making zero provider requests.

The simulator clones state and its idempotency records before attempting a whole batch of validated calls. Any failure discards the candidate state. Only a fully successful batch is committed, and already committed workflow steps are never revisited. The adaptive HTTP endpoint returns validated tool proposals. Actual tool execution in this phase is limited to the fixed local benchmark simulator.

## Policies and recovery matrix

| Policy | Initial selection | Behavior after a failed step |
|---|---|---|
| Always local | Llama 3.2 1B | Terminate. Explicit simulator-only tool use is available for the research comparator. |
| Always GPT-OSS 20B | GPT-OSS 20B | Terminate. |
| Always GPT-OSS 120B | GPT-OSS 120B | Terminate. |
| Always Qwen | Qwen 3.8 27B | Terminate. |
| Same-model retry | Requested initial model | Resend once when the model, provider, and budget remain eligible. |
| Fixed-order fallback | Requested initial model | Choose the first eligible different model in the order 20B, 120B, Qwen, Llama. |
| Failure-aware adaptive | Highest-ranked compatible model | Choose an action from the observable failure and the remaining safe alternatives. |

| Observable failure or condition | Adaptive action |
|---|---|
| Invalid JSON or schema violation with a public target schema | Regenerate on the same eligible model using its native schema mode and a validation repair instruction. |
| Missing, unexpected, or badly typed arguments, required-call or abstention violation, exact instruction failure | Repair once with the same eligible model. |
| Observable workflow constraint or simulated pre-commit execution failure | Discard staged effects and repair once, within the current workflow step. |
| Unknown tool or model-specific unavailability | Switch to a compatible alternate. Another Groq model is eligible for a model-specific failure. |
| Provider-wide outage, timeout, or rate limit | Exclude that provider for the execution. Use an eligible independent provider or terminate. Local fallback is restricted to tasks that can safely run without tool actions. |
| Authentication, billing restriction, unknown adaptive failure, exhausted budget or unavailable compatible model | Terminate with a typed failure and a sanitized routing reason. |

All three recovery policies see the same public constraints and the same provider exclusion rules. Their common harness uses equal attempt, token, deadline, and workflow limits. The controlled run fixes GPT-OSS 20B and the same first synthetic failure for each policy. Model failover within Groq shares provider-wide quota and availability. The endpoint also keeps tool and strict schema modes separate as required by the provider. [Groq structured outputs](https://console.groq.com/docs/structured-outputs) · [Groq quota semantics](https://console.groq.com/docs/rate-limits)

The development pilot used the first hash snapshot. Before the held-out run I added the same deadline guard to the quota lookup and the simulator commit boundary, then froze the updated hashes and ran the regression tests. Policy rules, ranking data, and cases stayed fixed. No development execution reached its wall-clock budget. [Development snapshot](phase3-development-policy.json) · [Verified held-out freeze](phase3-policy-freeze.json)

## Baseline and quota plan

At the start of Phase 3 the local baseline covered all 60 cases. Each Groq model had 12 recorded cases and 48 pending. The three pending windows represented 144 model/case rows, at most 153 requests, and **217,953 conservatively reserved tokens**. The shared ledger had **105,031** reserved-token headroom at the first planning check. The first continuation window was capped at **58,000** reserved tokens, leaving room for the policy pilots. The development policy pilot plan called for at most 33 cloud attempts and 45,627 reserved tokens. The frozen held-out plan called for at most 12 cloud attempts and 16,134 reserved tokens.

The baseline uses one SQLite checkpoint per dataset fingerprint, model, and case under the pinned seed-7 protocol. It imports the recorded Phase 2 observations idempotently, leases unfinished pairs while a worker runs, persists each completed result, and returns pending rows on restart. Provider-level admission restrictions stop a window and release the unfinished pair for a later run. A blocked call is reported separately from scored cases. Minute pacing uses the same ledger as the API. The daily guard leaves the remaining cloud coverage resumable. Published Groq Free limits and the more conservative local caps are checked separately. [Free-tier limits](https://console.groq.com/docs/rate-limits)

## Measured baseline coverage

The checkpoint contains **40** newly measured cloud case/model rows in addition to the 36 imported Phase 2 rows. The last continuation stopped at `window_budget`. Reported token totals and estimates omit unknown provider usage.

| Cloud model | Development recorded | Held-out recorded | New passes / cases | Reported new input / output | New attempts missing usage | Still pending |
|---|---:|---:|---:|---:|---:|---:|
| GPT-OSS 20B | 20 | 6 | 13/14 | 2,905 / 718 | 0 | 34 |
| GPT-OSS 120B | 19 | 6 | 13/13 | 2,749 / 775 | 0 | 35 |
| Qwen 3.8 27B | 19 | 6 | 9/13 | 4,020 / 487 | 4 | 35 |

**Remaining cloud baseline:** 104 case/model rows, at most 113 requests and 155,567 estimated reserved tokens. Missing coverage stays explicit in the checkpoint by case ID. [First window](phase3-baseline.json) · [Latest baseline checkpoint](phase3-baseline-final.json)

## Development and held-out policy pilots

The development pilot recorded 33/33 planned rows and exited with `complete`. The frozen held-out pilot recorded 6/6 planned rows and exited with `complete`. The latter uses the two fixed public held-out cases listed in the freeze file.

| Cohort | Policy | Tasks passed | Recovery steps validated / attempted | Logical / provider attempts | Logical attempts per success | Rejected tool calls | Unintended mutations |
|---|---|---:|---:|---:|---:|---:|---:|
| Natural development | always-local | 1/3 | 0/0 | 3 / 3 | 3.00 | 2 | 0 |
| Natural development | always-gpt-oss-20b | 3/3 | 0/0 | 3 / 3 | 1.00 | 0 | 0 |
| Natural development | always-gpt-oss-120b | 3/3 | 0/0 | 3 / 3 | 1.00 | 0 | 0 |
| Natural development | always-qwen | 2/3 | 0/0 | 3 / 3 | 1.50 | 0 | 0 |
| Natural development | same-model-retry | 3/3 | 0/0 | 3 / 3 | 1.00 | 0 | 0 |
| Natural development | fixed-order-fallback | 3/3 | 0/0 | 3 / 3 | 1.00 | 0 | 0 |
| Natural development | failure-aware-adaptive | 3/3 | 0/0 | 3 / 3 | 1.00 | 0 | 0 |
| Controlled injected | same-model-retry | 2/4 | 2/2 | 6 / 2 | 3.00 | 1 | 0 |
| Controlled injected | fixed-order-fallback | 3/4 | 3/3 | 7 / 3 | 2.33 | 1 | 0 |
| Controlled injected | failure-aware-adaptive | 3/4 | 3/3 | 7 / 3 | 2.33 | 1 | 0 |
| Frozen held-out | same-model-retry | 2/2 | 0/0 | 2 / 2 | 1.00 | 0 | 0 |
| Frozen held-out | fixed-order-fallback | 2/2 | 0/0 | 2 / 2 | 1.00 | 0 | 0 |
| Frozen held-out | failure-aware-adaptive | 2/2 | 0/0 | 2 / 2 | 1.00 | 0 | 0 |

| Cohort | Policy | Median end-to-end ms | Median decision ms | Reported input / output tokens | Missing usage attempts | Known estimate USD / passed task |
|---|---|---:|---:|---:|---:|---:|
| Natural development | always-local | 4,723.3 | 1.861 | 533 / 90 | 0 | — |
| Natural development | always-gpt-oss-20b | 380.0 | 0.800 | 544 / 119 | 0 | 0.00004511 |
| Natural development | always-gpt-oss-120b | 481.9 | 0.786 | 544 / 135 | 0 | 0.00009179 |
| Natural development | always-qwen | 319.1 | 4.603 | 848 / 77 | 1 | 0.00049320 |
| Natural development | same-model-retry | 559.1 | 3.346 | 544 / 119 | 0 | 0.00004511 |
| Natural development | fixed-order-fallback | 490.5 | 3.267 | 544 / 119 | 0 | 0.00004511 |
| Natural development | failure-aware-adaptive | 500.9 | 3.585 | 544 / 119 | 0 | 0.00004511 |
| Controlled injected | same-model-retry | 303.7 | 2.683 | 336 / 80 | 0 | 0.00004296 |
| Controlled injected | fixed-order-fallback | 400.3 | 2.941 | 384 / 100 | 0 | 0.00005637 |
| Controlled injected | failure-aware-adaptive | 515.5 | 1.849 | 437 / 102 | 0 | 0.00003212 |
| Frozen held-out | same-model-retry | 654.7 | 4.689 | 346 / 92 | 0 | 0.00004597 |
| Frozen held-out | fixed-order-fallback | 526.8 | 3.316 | 346 / 92 | 0 | 0.00004597 |
| Frozen held-out | failure-aware-adaptive | 379.8 | 2.466 | 346 / 92 | 0 | 0.00004597 |

Constrained regeneration and validated steps are runtime measures. Task success additionally requires passing the offline scorer. Injected provider failures are instantaneous local substitutions, so their end-to-end times cannot be used as a proxy for real outage duration. Deliberate pacing between cases is outside the per-case latency. The known equivalent cost per pass includes failed dispatched attempts with known reported usage.

### Failure-specific recovery

| Cohort | Policy | Initial failure | Opportunities | Recovery attempted | Runtime resolved | Final task passed after recovery |
|---|---|---|---:|---:|---:|---:|
| Controlled injected | same-model-retry | `malformed_json` | 1 | 1 | 1 | 1 |
| Controlled injected | same-model-retry | `missing_tool_arguments` | 1 | 1 | 1 | 1 |
| Controlled injected | same-model-retry | `provider_unavailability` | 1 | 0 | 0 | 0 |
| Controlled injected | same-model-retry | `rate_limit_exhaustion` | 1 | 0 | 0 | 0 |
| Controlled injected | fixed-order-fallback | `malformed_json` | 1 | 1 | 1 | 1 |
| Controlled injected | fixed-order-fallback | `missing_tool_arguments` | 1 | 1 | 1 | 1 |
| Controlled injected | fixed-order-fallback | `provider_unavailability` | 1 | 1 | 1 | 1 |
| Controlled injected | fixed-order-fallback | `rate_limit_exhaustion` | 1 | 0 | 0 | 0 |
| Controlled injected | failure-aware-adaptive | `malformed_json` | 1 | 1 | 1 | 1 |
| Controlled injected | failure-aware-adaptive | `missing_tool_arguments` | 1 | 1 | 1 | 1 |
| Controlled injected | failure-aware-adaptive | `provider_unavailability` | 1 | 1 | 1 | 1 |
| Controlled injected | failure-aware-adaptive | `rate_limit_exhaustion` | 1 | 0 | 0 | 0 |

| Cohort | Origin | Runtime failure labels | Offline failure labels |
|---|---|---|---|
| Natural development | natural | `missing_tool_arguments` × 2 · `schema_violation` × 1 | `final_state_mismatch` × 1 |
| Controlled injected | injected | `malformed_json` × 3 · `missing_tool_arguments` × 3 · `provider_unavailability` × 3 · `rate_limit_exhaustion` × 3 | `final_state_mismatch` × 3 |
| New fixed-model baseline | natural | `invalid_tool_arguments` × 3 · `schema_violation` × 1 | `final_state_mismatch` × 1 · `unexpected_tool_call` × 1 |

### Quota, spend, and data readiness

Phase 3 recorded **40** cloud baseline calls and **30** routed-pilot cloud calls in the shared database. The independent live regression added one Groq call. Actual expenditure was **₹0**. Known equivalent cloud inference cost across the baseline and pilots was **USD 0.00980401**, excluding unreported usage. The shared ledger had 111 requests and 153,916 reserved tokens including Phase 2 history. It still showed 6,084 reserved-token headroom at the final snapshot.

The [development feature export](phase3-routing-features.jsonl) contains **41** attempt rows for **3** independent development cases across **3** workflow families. Its outcomes separate synthetic attempts from live responses. Repeated policies on the same case do not create independent examples. The sample is insufficient for meaningful family-separated classifier training and validation, so Phase 3 remains deterministic.

[Development run](phase3-development.json) · [Frozen held-out run](phase3-heldout.json) · [Policy freeze](phase3-policy-freeze.json)

## Interpretation

Both GPT-OSS pinned models and all three recovery policies passed **3/3 natural development cases**. Qwen passed **2/3** and Llama passed **1/3**. The natural failures occurred on pinned Qwen and Llama runs, so the natural cohort supplied no failed initial attempt for the recovery policies.

In the controlled comparison, adaptive recovery and fixed fallback each passed **3/4**, while same-model retry passed **2/4**. Same-model retry resolved the JSON and argument cases. Fixed and adaptive policies also completed the synthetic outage case by moving the schema task to Ollama. The simulated rate-limited tool task terminated for all three policies because the remaining provider did not satisfy tool safety. Adaptive and fixed fallback tied on task outcomes. Adaptive selected different actions for the JSON and argument cases, and the sample leaves an advantage over fixed fallback unestablished.

The frozen held-out run covered two distinct workflows. All three policies passed **2/2**, with zero recovery opportunities. A larger held-out set containing verified failures is needed to compare recovery on unseen tasks.

## Regression and resource measurements

- **82 mocked tests passed**, including all Phase 1 and 2 tests. The two independent live regressions passed. Ollama returned HTTP 200 for the structured smoke request in **2,507.3 ms** with 36 input and 6 output tokens. GPT-OSS 20B returned HTTP 200 for the native tool smoke request in **451.8 ms** with 141 input and 41 output tokens. Both traces persisted.
- Recovery tests cover all seven policies, deadline enforcement during provider work and availability lookup, aggregate token and attempt caps, provider outages, rate limits, model-specific HTTP 404, authentication and billing termination, safe local fallback, and simulator rollback after a partially applied batch and an injected tool failure.
- `pip check` passed. The build verification confirmed the packaged policy profile, benchmark manifest, and Apache-2.0 license. Uvicorn served discovery, metadata-only routing history, recovery statistics, trace retrieval, and the existing Phase 1 and 2 routes over loopback.

| Measurement | Observed result |
|---|---|
| First baseline window | 662.25 s elapsed, 49,052 KiB peak process RSS |
| Resumed baseline window | 30.55 s elapsed, 48,604 KiB peak process RSS |
| Development pilot | 343.16 s elapsed, 58,660 KiB peak process RSS |
| Frozen held-out pilot | 101.13 s elapsed, 57,428 KiB peak process RSS |
| Mocked regression | 4.60 s elapsed, 75,408 KiB peak process RSS |
| Independent live regression | 4.95 s elapsed, 68,624 KiB peak process RSS |
| Uvicorn metadata smoke | 58,580 KiB peak process RSS |
| Shared SQLite database | 532,480 bytes, or 520 KiB, after the pilots and baseline windows |

Wall times include pacing and setup. Process RSS excludes the Ollama daemon and hosted inference infrastructure.

## API and security

| Method | Endpoint | Response |
|---|---|---|
| POST | `/v1/infer/adaptive` | Inference under the selected policy, normalized attempts, budget outcome, and routing ID |
| GET | `/v1/routing/policies` | The seven policy identifiers |
| GET | `/v1/routing/models` | Declared modes and context, observed development reliability, latency and usage, pricing, availability, and local quota headroom |
| GET | `/v1/routing/history`, `/v1/routing/history/{routing_id}` | Recent records or one metadata-only routing execution |
| GET | `/v1/routing/recovery` | Recovery attempts and validated steps over the most recent 100 executions |
| GET | `/v1/traces/{trace_id}` | Underlying inference metadata |

Routing histories store sanitized identifiers, reasons, timing, budget, and failure categories. They omit credentials, prompt contents, raw provider errors, generated content, reference answers, and tool arguments. Underlying inference traces remain metadata-only. The credential file and SQLite database retain owner-only permissions. Original feasibility evidence and all Phase 2 reports matched their original checksums. The Git audit checked the candidate files and SQLite for credentials, verified excluded local configuration and database files, and matched the hashes and Apache-2.0 attribution for the redistributed benchmark subset.

## Git readiness and Phase 4

The [proposed checkpoint inventory](phase3-checkpoint.txt) lists the approved Phase 1 and 2 artifacts and Phase 3 implementation, tests, reports, and feature data. The proposed commit subject is **Add benchmarked model routing and bounded recovery**. The Git remote matches the supplied project URL. The branch is unborn, the index is empty, and Git author name and email remain unset. Commit and push await explicit approval.

Continue the fixed baseline from the checkpoint across later free-tier windows. Expand the matched recovery study to more independent workflow families, including natural failures on the primary model and held-out fault injections. Preserve the frozen comparison design, quantify paired outcome uncertainty, and compare inference effort and successful task delivery before choosing a default recovery policy. Keep deterministic routing until the data support meaningful family-separated training and validation.

**Phase 3 implementation and verification are complete. Phase 4 awaits approval.**

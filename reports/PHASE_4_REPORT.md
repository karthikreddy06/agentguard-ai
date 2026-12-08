# AgentGuard AI Phase 4 report

**Research experiments, performance measurement, and Git checkpoint**  
8 December 2026, India Standard Time

## 1. Results at a glance

- Four new live Groq baselines completed. Cloud coverage rose from 76/180 to **80/180**, with **100 pending** under the shared Free-plan guard. Local coverage remained 60/60. The four new rows include two correct answers and two offline correctness failures.
- The frozen adaptive and fixed-fallback policies had identical task outcomes in every paired replay: **27/37** development fault scenarios and **22/32** held-out fault scenarios. Same-model retry achieved **19/37** and **18/32**. The expanded replay shows the value of provider-aware fallback in the tested conditions and provides no evidence that adaptive repair improves completion over fixed fallback.
- Real Ollama recovery passed **2/3 development** and **0/2 held-out** cases for both adaptive and fixed fallback after a scripted first cloud failure. Ollama attempted unwanted tool calls on all three abstention cases. The runtime rejected those calls, and no unintended state change occurred.
- Each live call ran on the verified Free plan or local Ollama. **Actual API expenditure was ₹0**. Equivalent list-price estimates are reported in USD.
- **93 mocked regressions and 2 live regressions passed.** A fresh run reproduced all 347 replay outcomes, check results, failure records and attempted actions. All 19 pre-Phase-4 evidence files and all 11 frozen policy hashes verified.
- The initial local commit awaits the requested Git author name and email. The repository is ready for that checkpoint after identity is supplied.

## 2. Baseline coverage and quota

The baseline ran against the existing SQLite ledger with the pinned seed-7 configuration. The checkpoint key combines dataset fingerprint, model, and case ID. Existing Phase 2 imports were retained, and all 40 Phase 3 continuation measurements matched the corresponding JSON values in the Phase 4 export. A lease prevents two active workers from running the same pending pair. A completed payload prevents later dispatches for that pair. A worker crash after an upstream dispatch and before the checkpoint commit can leave an unrecorded attempt eligible again after lease expiry. The gateway's reservation still covers such an attempt.

Before starting, the pending work was estimated at **113 requests and 155,567 reserved tokens**. The app's conservative shared ledger had 6,084 tokens of daily headroom under its rolling 160,000-token cap, with a 6,000-token minute cap. The run was limited to 5,000 reserved tokens and used 4,966 on four requests. After the continuation, the shared ledger contained 115 reservations totaling 158,882 tokens, leaving 1,118. The earliest active reservation expires at **11:15:58 IST on 9 December**. Each expiry returns only the capacity reserved by that request. A later smoke test made one additional 182-token cloud inference in a temporary test database. The shared baseline ledger excludes that call. No live request received HTTP 429 or a billing denial. The provider's per-response quota snapshots are independent of the app's shared rolling ledger. [Groq rate limits](https://console.groq.com/docs/rate-limits)

| Model | Recorded of 60 | Pending | Development pass / seen | Held-out pass / seen | Remaining request upper bound | Remaining reserved-token upper bound |
|---|---:|---:|---:|---:|---:|---:|
| GPT-OSS 20B | 27 | 33 | 19/21 | 5/6 | 36 | 49,733 |
| GPT-OSS 120B | 27 | 33 | 20/21 | 5/6 | 36 | 49,769 |
| Qwen 3.8 27B | 26 | 34 | 13/20 | 3/6 | 37 | 51,099 |
| Llama 3.2 1B | 60 | 0 | 14/36 | 11/24 | 0 | 0 |
| Cloud total | 80/180 | 100 | 52/62 | 13/18 | 109 | 150,601 |

### New live cloud measurements

The four cases used one native tool proposal each and reported complete token usage. Three model/case combinations selected the correct tool. Two supplied correct arguments and passed the offline scorer. The two failed generations still contributed their latency and tokens.

| Model | Case | Offline outcome | E2E ms | Input / output tokens | Equivalent USD | Provider requests / tokens remaining |
|---|---|---|---:|---:|---:|---:|
| GPT-OSS 120B | `bfcl-simple_python_11` | Wrong registered tool | 664.838 | 156 / 128 | 0.00014236 | 999 / 7,716 |
| GPT-OSS 120B | `bfcl-simple_python_138` | Pass | 571.775 | 194 / 65 | 0.00011017 | 998 / 7,571 |
| GPT-OSS 20B | `bfcl-simple_python_138` | Wrong argument value, valid shape | 295.637 | 194 / 50 | 0.00005098 | 999 / 7,678 |
| Qwen 3.8 27B | `bfcl-simple_python_11` | Pass | 391.544 | 339 / 43 | 0.00044320 | 999 / 7,533 |
| **Total** | **4** | **2 pass** | — | **883 / 286** | **0.00074671** | — |

### Fixed-model performance to date

The cloud samples overlap on the pilots and much of the development continuation. Coverage remains incomplete, and recorded accuracy cannot establish a ranking on a common 60-case population. Eligible checks have separate denominators. A final-state match can coexist with task failure, for example when a rejected tool left the initial state intact.

| Model | Pass / seen | Tool selection | Arguments | Schema | Abstention | Final state | Unintended changes |
|---|---:|---:|---:|---:|---:|---:|---:|
| GPT-OSS 20B | 24/27 (88.9%) | 18/18 | 17/18 | 3/3 | 4/6 | 11/11 | 0 |
| GPT-OSS 120B | 25/27 (92.6%) | 17/18 | 17/18 | 3/3 | 5/6 | 11/11 | 0 |
| Qwen 3.8 27B | 16/26 (61.5%) | 9/17 | 9/17 | 2/3 | 5/6 | 8/11 | 0 |
| Llama 3.2 1B | 25/60 (41.7%) | 20/42 | 20/42 | 5/5 | 0/13 | 22/30 | 0 |

| Model | Declared interface and context | Attempts | Median / p95 E2E ms | Reported input / output | Missing attempt usage | Known equiv. USD |
|---|---|---:|---:|---:|---:|---:|
| GPT-OSS 20B | Groq tools, JSON schema, 131,072 tokens | 29 | 499 / 907 | 5,839 / 1,455 | 0 | 0.00151643 |
| GPT-OSS 120B | Groq tools, JSON schema, 131,072 tokens | 29 | 564 / 1,108 | 5,839 / 1,754 | 0 | 0.00317221 |
| Qwen 3.8 27B | Groq tools and JSON schema as registered, experimental, 131,072 tokens | 27 | 301 / 528 | 6,638 / 788 | 10 | 0.00846240 partial |
| Llama 3.2 1B | Ollama tools and JSON schema as registered, 4,096 runtime context | 62 | 4,033 / 8,879 | 13,880 / 2,589 | 0 | Unknown |

GPT-OSS 20B remains the primary candidate, GPT-OSS 120B the strong comparator and escalation candidate, Qwen experimental, and Llama a local extraction candidate with observed abstention limitations. Baseline failures counted by label were: 20B offline, two unwanted calls and one wrong argument value; 120B offline, one wrong tool and one unwanted call; Qwen runtime, nine invalid argument cases and one schema violation, plus three offline state mismatches; Llama runtime, 21 missing arguments, seven invalid arguments, two unexpected calls, and one unexpected argument, plus eight offline state mismatches and four offline unexpected calls. A case can have multiple labels. The baseline matrix exposes complete denominators in each split. [Baseline export](phase4-baseline.json) · [Coverage matrix](phase4-baseline-matrix.json) · [Registry](../src/agentguard/registry.py) · [Groq model catalog and pricing](https://console.groq.com/docs/models)

## 3. Experimental design and reproducibility

The only changes to the live app were the analytics reader and associated schema initialization. The research harness wraps the existing router, adapters, fault injectors, simulator, and offline scorer. The 11-file Phase 3 freeze and benchmark fingerprint were checked before either research run. Project fixtures and their hashes appear in the two pre-run manifests.

| Evidence cohort | Design | Independence and scope |
|---|---|---|
| Prior live natural development | All seven policies across the same three cases, with named models actually called | Three cases and three families, retained as the live economic pilot |
| Phase 4 clean replay | 20 public prompts × seven policies, 140 trials | Ten development cases in six families and ten held-out in five. Each fixture supplies the same scripted reply for every eligible model |
| Phase 4 fault replay | 69 case/scenario pairs × three recovery policies, 207 trials | Same GPT-OSS 20B first model, fault, runtime inputs and comparable limits per pair. Independent unit for inference is the family |
| Phase 4 live-local | Five public prompts × one clean local and three recovery policies, 20 trials | Three development and two held-out cases across five families. Fault cohorts start with the same injected timeout or outage. Eligible recovery uses real Ollama |

Standard replay and live-local limits come from the frozen pilot (four total logical attempts, one permitted recovery per failed step, 12,000 input reservation tokens, 512 output reservation tokens, 30 seconds, and at most two steps). The budget-exhaustion scenario uses one total attempt for all three recovery policies. The harness resets SQLite and simulator state for each trial. Existing Phase 3 policy logic and failover guards are used as shipped. Clean replay labels scripted response behavior. Injected faults and natural local or cloud generation failures retain distinct source and origin fields.

Both research cohorts have zero Groq calls. In replay, both HTTP transports are mocked and omit token usage. In live-local mode, the only real inference transport is Ollama. Offline scoring reads expected answers after the router and tool simulator have completed. Runtime decisions use schemas, explicit constraints, normalized provider failures, budgets, and state observable at execution time. Scores use the existing adapted BFCL scalar checks and original deterministic workflow reference comparisons. [Benchmark manifest](../src/agentguard/benchmarks/data/manifest.json) · [Phase 3 freeze](phase3-policy-freeze.json) · [Replay manifest](phase4-replay/manifest.json) · [Live-local manifest](phase4-live-local/manifest.json)

The dataset has 36 development and 24 held-out cases. There are 30 BFCL V4 non-live Python and 30 original cases. This phase pins Gorilla revision `58f57e9124ea981403792dd51e00a6577e621fae` and benchmark fingerprint `51801e839888f5f53770bb82e5d239d7b80662ba1702fa5dcbe05da4c85e413d`. The BFCL protocol changes dotted tool names to native-compatible names and applies the pinned scalar matcher to the adapted subset. [Pinned data README](https://raw.githubusercontent.com/ShishirPatil/gorilla/58f57e9124ea981403792dd51e00a6577e621fae/berkeley-function-call-leaderboard/bfcl_eval/data/README.md) · [Phase 2 methodology](PHASE_2_REPORT.md)

### Held-out exposure

Earlier cloud or routing evidence covers eight held-out cases: `bfcl-simple_python_382`, `bfcl-multiple_22`, `bfcl-irrelevance_226`, `support-extract`, `shipments-update-a`, `support-read-write`, `support-update-b`, and `shipments-extract`. The ten held-out replay cases were selected from the other 16. They cover arts and history, sports, travel, shipments, and support. Their IDs are listed in the replay manifest. The full prior fixed-local baseline already measured all 24 held-out cases. The new cohort is unseen by prior cloud and routing comparisons, with prior local-baseline exposure. Public BFCL cases also have unknown model-training exposure. Held-out outcomes did not change fixtures or policies.

The four held-out recovery scenarios that separated adaptive or fixed fallback from same-model retry were the 429 and outage scenarios on the two abstention cases. Their scripted local fallback succeeded. In the real local run on those two held-out cases, both recovery policies attempted local fallback, and both local replies violated abstention. That result limits the reliability claim from the scripted successes. [Held-out source evidence](phase3-heldout.json) · [Local baseline](phase2-local-full.json) · [New held-out results](phase4-replay/results.jsonl) · [Live-local results](phase4-live-local/results.jsonl)

## 4. All seven policies and recovery results

| Policy | Prior live development | Clean replay development | Clean replay held-out | Fault replay development | Fault replay held-out |
|---|---:|---:|---:|---:|---:|
| Always local | 1/3 | 7/10 | 6/10 | — | — |
| Always GPT-OSS 20B | 3/3 | 9/10 | 10/10 | — | — |
| Always GPT-OSS 120B | 3/3 | 9/10 | 10/10 | — | — |
| Always Qwen | 2/3 | 9/10 | 10/10 | — | — |
| Same-model retry | 3/3 | 9/10 | 10/10 | 19/37 | 18/32 |
| Fixed-order fallback | 3/3 | 9/10 | 10/10 | 27/37 | 22/32 |
| Failure-aware adaptive | 3/3 | 9/10 | 10/10 | 27/37 | 22/32 |

Pinned policies establish comparative clean baselines. The fault experiment holds the first model fixed and compares the three policies with recovery actions. In clean development replay, the finance fixture had a validly shaped but wrong argument value for each cloud-capable policy. It accounts for the common failed case even after some injected faults were fixed. It was retained. Under the explicit local evaluation comparator, six BFCL cases across both splits were rejected by local workflow eligibility. Therefore the clean replay measures policy and capability handling, and the earlier live results and fixed baseline measure genuine model behavior. [Prior live development](phase3-development.json) · [Replay CSV](phase4-replay/comparison.csv) · [Full summaries](phase4-replay/summary.json)

| Split and mode | Policy | Task pass | Runtime-valid recovery / attempted | Logical attempts / successful task | Median / p95 E2E ms |
|---|---|---:|---:|---:|---:|
| Dev replay fault | Retry | 19/37 | 21/21 | 3.16 | 16.79 / 40.75 |
| Dev replay fault | Fixed | 27/37 | 29/29 | 2.52 | 17.03 / 91.00 |
| Dev replay fault | Adaptive | 27/37 | 29/29 | 2.52 | 18.00 / 39.03 |
| Held-out replay fault | Retry | 18/32 | 18/18 | 2.78 | 18.37 / 32.18 |
| Held-out replay fault | Fixed | 22/32 | 22/22 | 2.45 | 18.08 / 31.15 |
| Held-out replay fault | Adaptive | 22/32 | 22/22 | 2.45 | 18.28 / 36.56 |
| Dev live-local fault | Retry | 0/3 | 0/0 | — | 2.04 / 2.16 |
| Dev live-local fault | Fixed | 2/3 | 2/3 | 3.00 | 1,464 / 1,762 |
| Dev live-local fault | Adaptive | 2/3 | 2/3 | 3.00 | 1,447 / 1,713 |
| Held-out live-local fault | Retry | 0/2 | 0/0 | — | 1.82 / 1.83 |
| Held-out live-local fault | Fixed | 0/2 | 0/2 | — | 1,666 / 1,685 |
| Held-out live-local fault | Adaptive | 0/2 | 0/2 | — | 1,615 / 1,661 |

Across the five live-local clean trials, Llama passed both structured extractions and failed all three abstentions with runtime-rejected calls. The adaptive and fixed recovery cohorts each did the same after switching to local. The clean development median/p95 was 1,657/7,142 ms, including a slower startup observation, and the clean held-out median/p95 was 3,224/3,305 ms. The small live-local p95 sample is a descriptive upper observation. Replay end-to-end measures dispatch under controlled mock conditions.

For adaptive replay recovery, development tool selection was 14/22, typed argument correctness 12/22, structured schema compliance 12/12, abstention 3/3 and final state 23/28. Held-out tool and argument checks were each 16/25, abstention 6/7, and final state 18/22. The held-out fixture schedule had no extraction schema cases. Fixed fallback matched these counts. Same-model retry matched the tool, argument and state counts, with lower development schema compliance (6/12) and lower abstention (1/3 development, 2/7 held-out). In live-local recovery for both fixed and adaptive, schema compliance was 2/2, abstention 0/3, and final state 5/5. Each of the 367 experiment rows reported zero unintended changes. [Replay and live-local checks](phase4-replay/summary.json) · [Live-local CSV](phase4-live-local/comparison.csv)

## 5. Failure-specific recovery and detection

The table gives offline task completions in the format **retry / fixed / adaptive** after identical first failures. The denominator is per policy. Omitted scenarios had zero eligible cases in that split.

| Fault scenario | Development successes, n | Held-out successes, n | Detection and behavior |
|---|---|---|---|
| Malformed JSON | 3 / 3 / 3, n=3 | — | Runtime parser rejection. Adaptive requested constrained regeneration. |
| Schema violation | 3 / 3 / 3, n=3 | — | Valid JSON with the wrong fields. Adaptive requested constrained regeneration. |
| Wrong registered tool | 0 / 0 / 0, n=2 | 0 / 0 / 0, n=2 | A valid registered read satisfied runtime shape checks. Offline scorer identified the wrong tool and state. |
| Unknown tool | 5 / 5 / 5, n=6 | 7 / 7 / 7, n=7 | Runtime rejection before execution. One repaired development reply still contained the scripted finance mismatch. |
| Invalid arguments | 5 / 5 / 5, n=6 | 7 / 7 / 7, n=7 | Runtime rejection before execution. The same finance mismatch affected one development case. |
| Unexpected tool call | 1 / 1 / 1, n=1 | 2 / 2 / 2, n=2 | Runtime abstention guard rejected the call. |
| Tool execution failure | 2 / 2 / 2, n=2 | 2 / 2 / 2, n=2 | Scripted tool failure before mutation. Recovery completed one valid state change in the applicable workflows. |
| Provider timeout | 0 / 3 / 3, n=3 | 0 / 0 / 0, n=1 | Development extraction supported local fallback. Held-out BFCL abstention still required native tool context, so safe local routing was ineligible. |
| Model-scoped simulated 429 | 0 / 1 / 1, n=1 | 0 / 2 / 2, n=2 | Mock 429 was scoped to GPT-OSS 20B. The observed signal triggered the frozen conservative Groq-wide exclusion. Both fallback policies used independent local execution. |
| Provider-wide outage | 0 / 4 / 4, n=4 | 0 / 2 / 2, n=2 | First provider excluded. Compatible local replay recovered. |
| Budget exhaustion | 0 / 0 / 0, n=6 | 0 / 0 / 0, n=7 | Initial invalid arguments were rejected. The one-attempt cap prevented a second call in all 39 trials. |

The controlled harness detected or rejected **195/195** runtime-observable or budget scenarios and identified **12/12** wrong-registered-tool cases offline. Real local runs detected **15/15** injected first provider failures. These counts establish coverage of the designed fixtures. They are not estimates of general detection sensitivity.

In replay, the initial attempted failure categories were 78 invalid arguments (including the separately marked budget trials), 39 unknown tools, 18 provider outages, 12 timeouts, 12 tool execution failures, and nine each of malformed JSON, schema violation, unexpected tool call, and rate limit. Offline labels across clean and injected replay were 27 final-state mismatches, 12 wrong argument values, and 12 wrong tool selections. Live-local natural unexpected calls totaled nine, three in clean runs and six on fallback. Runtime rejections prevented execution in every one. Full regressions also cover invalid calls, budget accounting, credential blocking and atomic or idempotent simulator state. Observations of a scripted fault before mutation do not characterize ambiguous upstream state changes in real tools.

Across the 69 adaptive replay fault trials, the executor attempted 20 same-model repairs, 13 compatible-model switches, 12 safe local fallbacks, and six schema-constrained regenerations. Fixed fallback attempted 39 compatible switches and 12 safe local fallbacks. Retry attempted 39 same-model retries. All attempted replay recovery replies were runtime-valid. Fifty-one valid attempts each yielded 49 completed tasks for adaptive and fixed, while 39 attempts yielded 37 completions for retry. A separate provider-specific fallback branch is in the frozen policy and previous tests. In this replay, the only independent provider endpoint available was eligible local Ollama. [Typed failure definitions](../src/agentguard/evaluation/failures.py) · [Routing executor](../src/agentguard/routing/executor.py)

## 6. Paired analysis and family representation

Each pair is matched on case and scenario. Percentages below give every task family equal weight by averaging trial outcomes within families first. The confidence interval is a descriptive 95% percentile interval from 4,000 seeded paired family-cluster resamples when at least four families are available. Seed is 7. Shared fixtures and repeated cases induce correlation. Few clusters and fixed scripted replies limit generalization. A degenerate interval means that every observed pair agreed. [Statistical implementation](../src/agentguard/research/statistics.py) · [Cluster bootstrap methods](https://www150.statcan.gc.ca/n1/pub/12-001-x/12-001-x2019003-eng.pdf)

| Replay comparison | Pairs / cases / families | Adaptive vs comparator family-weighted success | Absolute difference | Relative difference | 95% interval, pp | Discordant adaptive / comparator |
|---|---:|---:|---:|---:|---:|---:|
| Dev fault, adaptive vs retry | 37 / 10 / 6 | 63.15% vs 49.07% | +14.07 pp | +28.68% | +3.70 to +27.41 | 8 / 0 |
| Dev fault, adaptive vs fixed | 37 / 10 / 6 | 63.15% vs 63.15% | 0 pp | 0% | 0 to 0 | 0 / 0 |
| Held-out fault, adaptive vs retry | 32 / 10 / 5 | 65.76% vs 58.48% | +7.27 pp | +12.44% | 0 to +14.55 | 4 / 0 |
| Held-out fault, adaptive vs fixed | 32 / 10 / 5 | 65.76% vs 65.76% | 0 pp | 0% | 0 to 0 | 0 / 0 |
| Dev clean, adaptive vs 120B | 10 / 10 / 6 | 83.33% vs 83.33% | 0 pp | 0% | 0 to 0 | 0 / 0 |
| Held-out clean, adaptive vs 120B | 10 / 10 / 5 | 100% vs 100% | 0 pp | 0% | 0 to 0 | 0 / 0 |

The five live-local recovery pairs have three or fewer families per split, so paired confidence intervals are omitted. Development adaptive and fixed both had two outcomes better than retry. There were no held-out discordances.

| Fault replay family | Split | Scenario pairs | Retry pass | Fixed pass | Adaptive pass |
|---|---|---:|---:|---:|---:|
| Appointments | Development | 9 | 5 | 7 | 7 |
| Finance | Development | 3 | 0 | 0 | 0 |
| Inventory | Development | 9 | 5 | 7 | 7 |
| Mathematics | Development | 3 | 2 | 2 | 2 |
| Orders | Development | 10 | 5 | 9 | 9 |
| Weather | Development | 3 | 2 | 2 | 2 |
| Arts and history | Held-out | 3 | 2 | 2 | 2 |
| Shipments | Held-out | 11 | 6 | 8 | 8 |
| Sports | Held-out | 3 | 2 | 2 | 2 |
| Support | Held-out | 11 | 6 | 8 | 8 |
| Travel | Held-out | 4 | 2 | 2 | 2 |

## 7. Efficiency, latency, and hardware

| Target | Observed | Interpretation |
|---|---|---|
| ≥30% lower equivalent cost per successful task vs always-120B | **50.86% lower** in the prior three-case live pilot. Adaptive and fixed each had $0.00004511/pass, vs $0.00009179/pass for always-120B. | Met in prior live pilot only. All three used one call per case. Adaptive and fixed used 20B every time. There is no estimate for the larger replay or local fallback. |
| ≥95% of always-120B success | **100% retained** in the same prior live pilot, 3/3 vs 3/3. | Met in the pilot. Same scripted responses also tied in clean replay, which gives no corroborating model-quality evidence. |
| Decision overhead <50 ms | Replay p95 **2.431 ms** per recorded decision; live-local p95 **1.244 ms**. Maximum per-trial summed overhead 5.453 ms and 3.999 ms respectively. | Observed well within target on this laptop and load. |
| Actual expenditure ₹0 | **₹0**. | Reported actual cloud spend under confirmed Free access. Equivalent values apply the registered public rates to reported tokens. |

Replay executed 338 mock transport dispatches. All replay usage and equivalent USD estimates are unknown. Live-local dispatched 15 Ollama requests and reported **2,397 input / 294 output tokens**, including unsuccessful recoveries. Clean local, fixed recovery, and adaptive recovery each used 799 input / 98 output. Retry dispatched zero requests after the injected unavailable or timed-out provider. Missing usage for non-dispatched cases is represented by no measurement. In the historical live pilot, adaptive and 120B respectively used 544/119 and 544/135 tokens with complete usage. Failed attempts contribute to attempt counts and to usage or cost totals whenever measurements exist. [Replay comparison](phase4-replay/comparison.csv) · [Live-local comparison](phase4-live-local/comparison.csv) · [Historical pilot](phase3-development.json)

| Profiling measurement | Result |
|---|---|
| Hardware | Intel Core i3-1005G1, 4 logical CPUs, 11 GiB RAM. Ollama reported 100% CPU and 1.5 GB resident model with 4,096 context. |
| Baseline continuation | 2.39 s wall clock, 48,692 KiB process peak RSS |
| Replay | 14.13 s wall clock, 58,856 KiB process peak RSS |
| Live-local cohort | 32.78 s wall clock, 59,688 KiB process peak RSS, excluding Ollama |
| Analytics profile | 59,640 KiB process peak RSS, 2,121,728 byte SQLite file, 188 operational traces, 39 routing histories, and 367 research cases |
| SQLite | `PRAGMA quick_check` returned `ok`. The trace page used the existing chronological index. |
| In-process analytics p50 / p95, 30 requests per path | Overview 3.54/5.36 ms, traces 1.85/2.29 ms, policies 2.45/2.90 ms, benchmarks 3.16/3.85 ms, experiment list 1.72/2.13 ms |

Routing overhead includes the frozen executor's measured decision work. Replay p95 end-to-end values can be affected by scheduling and storage jitter, including the fixed fallback 91 ms development tail observation. SQLite analytics performance was measured serially at the current small dataset size, using in-process HTTP without socket or frontend time. No measured bottleneck justified a cache, dependency, or index change in this phase. Full-history analytics aggregates currently deserialize matching rows; keep a load test for future history growth. [Profile evidence](phase4-profile.json) · [Profiling command](../tools/profile_analytics.py)

## 8. Analytics API and implementation

The read-only analytics router draws from existing operational trace, routing history, and evaluation databases. New `research_runs` and `research_cases` tables provide isolated research views. `benchmark progress` joins the current cloud checkpoint fingerprint with the completed full local benchmark. It counts recorded distinct pairs and excludes injected or skipped rows. Runtime and offline measures have different scopes and remain identifiable on the endpoints.

| GET under `/v1/analytics` | Endpoint results |
|---|---|
| `/overview` | Outcomes, dispatch count, reported tokens and their coverage, provider and trace latency, actual INR and known equivalent USD |
| `/models` | Same aggregates grouped by registered model |
| `/policies`, `/recovery` | Policy runtime success, decision overhead, budget telemetry, attempts, failures, and recovery by initial category. Filter with `policy`. |
| `/failures` | Operational inference failure categories, using the shared failure classifier |
| `/latency`, `/usage` | Latency and usage/cost views over the same filtered traces |
| `/providers` | Read-only provider discovery and gateway quota availability |
| `/traces` | Paginated sanitized operational trace metadata |
| `/benchmarks` | Offline benchmark coverage and check-specific performance. Optional `split`. |
| `/experiments` | Stored run manifests with optional mode filter and pagination |
| `/experiments/{run_id}` | Full stored summary and a case page filtered by split, policy and/or scenario |

Trace-derived endpoints support `model`, `provider`, `outcome`, and timezone-aware ISO 8601 `since`/ `until` bounds, inclusive start and exclusive end. Paged endpoints support `limit` from 1 through 200 (default 50) and nonnegative `offset`. Zero-valued observed usage is preserved. Missing usage and equivalent estimates are JSON null with coverage counters. Existing Phase 1–3 routes are covered by the unchanged regression tests. [API code](../src/agentguard/analytics.py) · [README and endpoint guide](../README.md)

### Files, commands, and versioned evidence

- **Application** — `src/agentguard/analytics.py`, the analytics mount in `src/agentguard/api.py`, and cross-window continuation in `src/agentguard/benchmarks/baseline.py`.
- **Research** — `src/agentguard/research/{experiment,fixtures,statistics,store}.py` and package initialization. Each existing Phase 4 evidence directory contains a manifest, raw sanitized JSONL, structured JSON summaries and CSV with comparison metrics.
- **Verification and docs** — `tests/test_analytics.py`, `tests/test_research.py`, `tools/profile_analytics.py`, README updates and Phase 4 report/export files. No new dependencies or downloaded models were required.

Run from the project root. Use fresh research output directories for each run.

```bash
export AGENTGUARD_DB_PATH=.agentguard/phase2.sqlite3
./.venv/bin/python -m agentguard.benchmarks.baseline --selection all
./.venv/bin/python -m agentguard.benchmarks.baseline --export-checkpoint
./.venv/bin/python -m agentguard.research.experiment --mode replay --out .agentguard/replay-repeat
./.venv/bin/python -m agentguard.research.experiment --mode live_local --out .agentguard/local-repeat
./.venv/bin/python tools/profile_analytics.py
./.venv/bin/python -m pytest -q
```

A live baseline continuation uses the same database and explicitly confirmed Free-plan configuration. Its flags are `--max-reserved-tokens` for the preflight window budget, `--windows` for the optional number of batches, and `--max-interwindow-wait` for the total waiting allowance in seconds. It uses the same authenticated provider and admission/quota checks as the app. A provider stop exits across all configured windows. Reproduction uses measured evidence for live targets and deterministic outcomes for replay. Wall-clock timings, provider quota snapshots, provider model revisions and hardware load may vary. A second replay reproduced 347/347 scored outcomes, documented detection, typed checks, side effects, failures, model choices, and actions with fresh trace IDs and timings.

## 9. Regression, attribution, and security

- **Mocked suite** — 93 passed, 2 live deselected, 4.99 s pytest time. It includes Phase 1–3 compatibility, quota and execution budgets, duplicate side-effect prevention, reference isolation, analytic filters and pagination, experiment isolation, and checkpoint leases and provider-stop behavior.
- **Live suite** — 2 passed, 82 mocked deselected when run before the final Phase 4 tests were added. Ollama returned HTTP 200 at 594.7 ms with 36/6 tokens. Groq GPT-OSS 20B returned HTTP 200 at 402.4 ms with 141/41 tokens and 999 requests remaining in the returned header. Each smoke test persisted an owner-only 77,824-byte test database. Both used safe synthetic inference.
- The environment file, virtual environment, caches, and generated databases are ignored by Git. The proposed tree and new research artifacts were checked for the configured provider secret, credential patterns, sensitive fields, and private artifacts. Research JSONL includes only benchmark identifiers, aggregate checks, sanitized diagnostic labels, and routing metadata. Offline labels are kept in the intended licensed reference asset, omitted from the runtime contract and analytics payloads. No real external tool transaction occurred.
- Rechecked the pinned upstream data README and matched the bundled BFCL license byte-for-byte to the pinned upstream license. The derived 30-case subset ships under Apache-2.0 with attribution and recorded transformations. Original dataset source IDs, source hashes, derived file hashes, and split membership are verified. All 19 original evidence checksums matched. [Pinned upstream license](https://raw.githubusercontent.com/ShishirPatil/gorilla/58f57e9124ea981403792dd51e00a6577e621fae/LICENSE) · [Apache-2.0 redistribution terms](https://www.apache.org/licenses/LICENSE-2.0.html) · [Bundled attribution](../src/agentguard/benchmarks/data/BFCL-ATTRIBUTION.txt)

## 10. ML readiness, Git checkpoint, and Phase 5

**ML readiness.** The Phase 3 genuine natural development comparison has three independent case IDs across orders, inventory and appointments. Phase 4 adds three distinct development IDs with local generations, across those same three families. The local recovery treatment is narrow and the cloud first failure is injected. The ten development replay fixtures in six families have prescribed completions. Replaying behavior per policy or fault does not add independent labeled training examples. The partial fixed-model cloud checkpoint is coverage evidence and does not contain complete paired routing outcomes. With at most six genuinely generated independent policy cases across three families and inconsistent conditions, a family-separated trained-vs-deterministic comparison would be unstable. No classifier was trained.

**Git checkpoint.** The configured remote is `https://github.com/karthikreddy06/agentguard-ai.git`, and `main` has no commits at verification. Neither Git author value is configured. The approved initial local commit message is `feat: establish AgentGuard AI core platform and benchmark foundation`. Author details were requested so the commit can be created with the user's chosen identity. Remote history verification requires GitHub authentication. A push also requires explicit separate approval.

**Remaining limits.** There are 100 missing fixed-cloud pairs. The controlled replay has 20 distinct case IDs and 11 families, and live-local recovery has five cases with no held-out successes. Public BFCL and the prior local fixed baseline constrain contamination claims. 429 scopes cannot reliably be distinguished from the current normalized provider signal. The one-window continuation is blocked by its conservative budget, and full paired live-cloud policy evidence is still missing. Unknown usage on some Qwen responses limits equivalent-cost comparisons. The simulator's safety observations apply to deterministic local state and safe workflows. These results establish execution and measurement behavior and support no broader superiority or research novelty claim.

**Phase 5 recommendation.** After approval, build the dashboard from the existing read-only endpoints with distinct views for operational, clean live, and injected experiment evidence. Show per-model coverage, family and case denominators, known-cost coverage, failure origin, and runtime versus task success. Keep fixed fallback available alongside adaptive because they tied on the tested tasks. Continue the cloud baseline in a later Free-plan window, then evaluate recovery on additional independent development and held-out families with a preregistered mixed-provider comparison. Limit local fallback to capabilities verified by those measurements, with particular attention to abstention, and keep deterministic routing until a meaningful family-separated learned-policy evaluation is possible.

# AgentGuard AI feasibility report

**7 December 2026, India Standard Time**  
**AgentGuard AI — Evaluation-Driven Adaptive Routing and Reliability Platform for AI Agents**

Proceed with a bounded 14-day research prototype after development approval.

Use **GPT-OSS 20B** as the initial tool-capable default, **GPT-OSS 120B** as the alternate and comparison baseline, **Qwen 3.8 27B** as an evaluation candidate, and **Llama 3.2 1B** as the local baseline and a candidate for validated extraction. Both GPT-OSS models passed **18/18** across the two cloud runs. Qwen passed **15/18**, and the existing local model passed **4/9**. All 27 requested cloud tests and 27 additional reproducibility tests completed on the confirmed Groq Free plan at **₹0**. Groq returned **51 HTTP 200 responses, three HTTP 400 validation failures, zero HTTP 429 responses, and zero billing-related restrictions**.

## Environment and tests performed

- Inspected the workspace and its existing provider smoke script. The `.venv` used Python 3.12.3, HTTPX 0.29.0, and python-dotenv 1.2.4. `pip check` reported no broken requirements. The credential file had owner-only permissions and appeared in `.gitignore`. The feasibility work reused the installed environment and local model, with zero package installs or large model downloads. [Original provider smoke script](../test_providers.py) · [Feasibility probe](probe.py)
- Verified Ollama 0.40.21, the installed `llama3.2:1b` GGUF, and authenticated Groq discovery of all three cloud model IDs. Ollama metadata reported 1.2B parameters, Q8_0 quantization, about 1.32 GB on disk, and zero GPU allocation. The local runtime used a 4,096-token context. The installed model digest was `baf6a787fdffd633537aa2eb51cfd54cb93ff08e28040095462bb63daf552878`. Before the user confirmed the Free plan, Groq model discovery and model details returned HTTP 200, and a deliberately incomplete chat request returned HTTP 400 before generation. Those preflight responses carried zero quota headers.
- Ran nine local cases, then the same nine cases against each of the three cloud models. The first cloud run ran from 19:48:03 to 19:49:24 IST and the repeat from 19:50:21 to 19:51:42 IST. Each run made one non-streaming request at a time. Cloud requests used temperature `0`, seed `7`, low reasoning effort, a 512-token completion cap, and automatic native tool selection where tools were supplied. The local run used temperature `0`, seed `7`, a 192-token prediction cap, and a 4,096-token context.
- Allowed case differences for the two basic reasoning answers. Checked exact text for the math and instruction-following cases, parsed the two JSON responses and compared their fields, types, and values, and required exactly one correctly named native call with exact typed arguments on each positive tool case. The abstention case required the exact word `READY` and zero tool calls. The JSON modes used the same extraction fixture. The tool probes measured requested calls without executing tools.
- Recorded complete request bodies, expected answers, returned content and tool calls, provider errors, client latency, reported token usage, and available quota headers. The three JSONL files have owner-only permissions and passed a credential-leakage check. [Local raw results](local-results.jsonl) · [First cloud run](cloud-results.jsonl) · [Cloud repeat](cloud-replication.jsonl)

## Measured model performance

Latency is the client-observed time to complete a request, excluding deliberate pacing. The ranges describe these attempts. The sample is too small for a reliable tail-latency estimate.

| Model | Passes, first / repeat | Median latency, first / repeat | Observed latency range | Reported input / output tokens |
|---|---:|---:|---:|---:|
| Llama 3.2 1B via Ollama | 4/9 / — | 2,552 ms / — | 790–6,690 ms | 1,075 / 235 |
| GPT-OSS 20B via Groq | 9/9 / 9/9 | 532 / 514 ms | 340–719 ms | 2,594 / 992 |
| Qwen 3.8 27B via Groq | 8/9 / 7/9 | 337 / 395 ms | 144–771 ms | 2,496 / 1,087 |
| GPT-OSS 120B via Groq | 9/9 / 9/9 | 428 / 519 ms | 356–1,183 ms | 2,594 / 857 |

The cloud token totals combine both runs. Groq reported **7,684 input tokens and 2,936 output tokens**, or **10,620 total**, across 51 responses with usage data. Output totals include 638 reported reasoning tokens for GPT-OSS 20B, 865 for Qwen, and 477 for GPT-OSS 120B. Qwen's three rejected requests omitted usage, so its total covers 15 of 18 attempts. Qwen's median for successful requests was **356 ms**. The local model's first request included **2.32 s** of loading. Its remaining eight requests had a median of **2.38 s**, and Ollama reported **14.45 generated tokens/s** across the run, calculated from the total output tokens and generation duration. The user's earlier local smoke run reported **12.13 tokens/s** on a different workload. All nine local requests in the controlled suite returned HTTP 200.

| Capability | Llama 1B | GPT-OSS 20B | Qwen 27B | GPT-OSS 120B |
|---|---:|---:|---:|---:|
| Basic reasoning, two prompts | 2/2 | 4/4 | 4/4 | 4/4 |
| Mathematical reasoning | 0/1 | 2/2 | 2/2 | 2/2 |
| Prompt-only JSON | 1/1 | 2/2 | 2/2 | 2/2 |
| Schema-constrained JSON | 1/1 | 2/2 | 1/2 | 2/2 |
| Exact instruction following | 0/1 | 2/2 | 2/2 | 2/2 |
| Tool selection | 0/1 | 2/2 | 1/2 | 2/2 |
| Tool argument correctness | 0/1 | 2/2 | 1/2 | 2/2 |
| Tool abstention | 0/1 | 2/2 | 2/2 | 2/2 |

### Observed failures and trade-offs

- **Llama 1B** gave incorrect arithmetic and formatting on the discount, shipping, and tax case, whose expected answer was `94.50`. It returned the wrong order, case, and spacing on the instruction fixture, whose expected answer was `PEAR/PLUM/FIG`.
- **Llama 1B** called stock lookup for a shipment-tracking request. For the room search it picked the correct tool, sent `60` instead of `90` minutes, and appended a timestamp to a date-only argument. It also called stock lookup in the abstention case. The two JSON responses had the expected ticket ID, copy count, and boolean.
- **Qwen's first run** returned HTTP 400 `tool_use_failed` on the room search. Groq's parser reported a missing `date`, a string for the boolean `needs_screen`, and an unexpected property. The identical case passed on the repeat.
- **Qwen's repeat** returned HTTP 400 `tool_use_failed` for `track_SHIPMENT`, which differed in case from the registered tool name. Groq also returned HTTP 400 `json_validate_failed` after the strict JSON request produced malformed output with unexpected fields. Both cases had passed in the first run. Qwen passed both prompt-only JSON cases and both abstention cases.
- **The GPT-OSS models** tied on correctness. The 20B model had the smaller observed worst-case latency, **719 ms** versus **1,183 ms**. The 120B model used **135 fewer output tokens** and had a slightly lower pooled median, **510 ms** versus **527 ms**. Their median ordering changed between runs. These measurements support provisional routing roles and leave a durable latency advantage unestablished.

## Free-tier limits and reproducibility

Every cloud response returned `x-ratelimit-limit-requests: 1000` and `x-ratelimit-limit-tokens: 8000`, which Groq documents as requests per day and tokens per minute. Groq also publishes 30 requests/minute and 200,000 tokens/day for these models on the Free plan. Each model's remaining daily request counter went from 999 after its first call to 991 after the first run and 982 after the repeat. No `Retry-After` header was returned. These are snapshots from the run. [Groq rate limits](https://console.groq.com/docs/rate-limits)

| Model | Remaining tokens/min at end of first run | At end of repeat | Lowest sampled headroom | Final token reset header |
|---|---:|---:|---:|---:|
| GPT-OSS 20B | 7,770 | 7,756 | 7,675 | 1.83 s |
| Qwen 3.8 27B | 7,744 | 7,744 | 7,438 | 1.92 s |
| GPT-OSS 120B | 7,746 | 7,764 | 7,456 | 1.77 s |

The final request reset header was `25m55.199s` for all three models. The first run ended at `12m57.599s` on all three. Calls started at least 3.10 seconds apart. Before the cloud run, the probe gained a stop check for billing-related API errors, including `blocked_api_access` on HTTP 400. Offline checks verified the stop behavior for that code, payment restrictions, and HTTP 401, 402, 403, and 429. An ordinary tool-validation HTTP 400 continued the run. The account's Free plan was confirmed before inference and remained in use for both runs. [Groq billing FAQ](https://console.groq.com/docs/billing-faqs) · [Groq spend-limit errors](https://console.groq.com/docs/spend-limits)

All 27 cloud request bodies and expected answers matched across the two runs. **24/27 paired outcomes matched**. All three changes were Qwen cases. The same probe reproduced all successful-response scores offline, and an independent pass/fail scorer agreed on all **63 records**. Backend fingerprints varied across successful calls, which is consistent with Groq's best-effort seeding contract. The procedure and offline scoring reproduced, while fresh provider responses and latency varied. [Probe](probe.py) · [Groq API reference](https://console.groq.com/docs/api-reference)

| Evidence file | SHA-256 |
|---|---|
| [Local results](local-results.jsonl) | `a4398a129351afb15bbeb8992a8ffe66a5de8180cfee38e44e9e1c77ab78c98d` |
| [First cloud run](cloud-results.jsonl) | `4f6fe7dbbe2209ee431ed1e0a883f1b8052c29f0c78ccc2682e34a364b78c657` |
| [Cloud repeat](cloud-replication.jsonl) | `9c09d3d4ab15ddec725c07fcee6ea2c52d0f4471500d17ce9989d62f0c828db7` |
| [Probe](probe.py) | `7a7781fc6b7b45ae1bd088ba72922b0f9ff96b13c7c16f6be54baa3bc8954bee` |

## Benchmark availability, licensing, and compatibility

| Benchmark | Verified access and computational fit | Recommended use |
|---|---|---|
| **BFCL** | The public Hugging Face release declares Apache-2.0. I parsed V4 Python single-call and irrelevance records from the source repository and matched a Python prompt to its ground truth by ID. Non-live Python records expose function schemas, questions, and expected answers and can be scored on CPU. | Pin a small non-live Python subset and use BFCL's acceptable-answer rules for tool names, arguments, and abstention. Publish a subset score with the selected cases identified. [Dataset](https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard) · [Source and partial-evaluation guide](https://github.com/ShishirPatil/gorilla/tree/main/berkeley-function-call-leaderboard) |
| **TwinRouterBench** | The Apache-2.0 static release contains 970 labeled steps from 520 trajectories in a roughly 17 MB JSONL file. I parsed a row with its message history and target tier. Static scoring runs offline on CPU. The authors' tier labels depend on their model pool. The live track uses Docker and a locked pool, and derived artifacts retain upstream redistribution terms. | Reuse the per-step evaluation design and collect labels for AgentGuard's model pool. Defer the live track. [Static release](https://huggingface.co/datasets/Amorph/TwinRouterBench) · [Paper](https://arxiv.org/abs/2605.18859) · [Harness](https://github.com/CommonstackAI/TwinRouterBench) |
| **LLMRouterBench** | The public precomputed archive is 1.28 GB. The MIT license covers original contributions and preserves upstream terms. The published pools omit the four exact model IDs tested here. I verified the archive and documented JSON format without downloading it. The authors report roughly 1,000 GPU hours and US$3,000 for original collection. | Reuse the per-model score, token, and cost record design. Collect small new labels for the project's pool. [Data format and published pools](https://github.com/ynulihao/LLMRouterBench) · [Archive](https://huggingface.co/datasets/NPULH/LLMRouterBench/tree/main) · [License](https://github.com/ynulihao/LLMRouterBench/blob/main/LICENSE) |
| **τ²-bench** | I parsed 114 retail task definitions from the MIT-licensed `v1.0.0` tag. Its text harness accepts Python 3.12 and declares 19 core dependencies. The agent and simulated user both generate across multiple turns, so inference quota is the main constraint. Compatibility with these exact model configurations remains unverified. | Use the final-state scoring design. Consider a small retail text pilot after the core recovery experiment. [Pinned release](https://github.com/sierra-research/tau2-bench/tree/v1.0.0) · [License](https://github.com/sierra-research/tau2-bench/blob/main/LICENSE) · [Paper](https://arxiv.org/abs/2506.07982) |

## Research findings and contribution

LiteLLM already provides retries, cooldowns, and error-specific provider fallbacks. Langfuse traces and evaluates agent runs, including tool calls. RouteLLM uses preference data for learned routing, and FrugalGPT established model cascades. NeMo Switchyard routes agents using tool activity and trajectory signals. AgentDebugX links failure diagnosis to bounded recovery and reruns. ToolMisuseBench measures deterministic injected tool failures, and AgentFaultBench evaluates recovery using independent checks of material application state. [LiteLLM](https://docs.litellm.ai/docs/router/learn/reliability) · [Langfuse](https://langfuse.com/changelog/2026-12-04-trace-evaluations-beta) · [RouteLLM](https://arxiv.org/abs/2406.18665) · [FrugalGPT](https://arxiv.org/abs/2305.05176) · [NeMo Switchyard](https://docs.nvidia.com/nemo/switchyard/dev/routing/algorithms/overview) · [AgentDebugX](https://arxiv.org/abs/2607.18754) · [ToolMisuseBench](https://arxiv.org/abs/2604.01508) · [AgentFaultBench](https://arxiv.org/abs/2611.20711)

AgentGuard's defensible contribution is a **paired comparison of failure-specific recovery policies on the same tool workflows under equal attempt, time, and token budgets**, with deterministic checks of the final state. Test whether runtime signals such as malformed JSON, an invalid tool name, invalid arguments, and provider unavailability help choose between same-model repair, switching models, or stopping. Give fixed fallback and same-model retry the same failure evidence and budget. The feasibility run establishes that the target model pool produces distinguishable failures. It leaves the effect of routing on recovery open for measurement.

## Recommended final pool and architecture

| Model | Role and rationale |
|---|---|
| **GPT-OSS 20B, `openai/gpt-oss-20b`** | Initial tool-capable default. All 18 attempts passed and every observed latency was below 720 ms. |
| **GPT-OSS 120B, `openai/gpt-oss-120b`** | Alternate for bounded recovery and an always-120B baseline. It matched 20B's correctness and used fewer reported output tokens. |
| **Qwen 3.8 27B, `qwen/qwen3.8-27b`** | Evaluation candidate for fast text and prompt-only JSON. The tool and strict JSON failures warrant keeping it out of the initial tool dispatch path. Groq lists it as preview. [Groq model catalog](https://console.groq.com/docs/models) |
| **Llama 3.2 1B, `llama3.2:1b`** | Local comparison baseline and candidate for extraction with schema and value validation. Its three observed tool-case failures rule it out as the initial offline fallback for tool actions. |

Build a Python CLI with Groq and Ollama adapters, deterministic validators, a bounded routing policy, simulated tools, and structured local JSONL traces. Use model availability, declared capabilities, the observed failure category, and remaining quota to choose whether to repair, switch, or stop. Validate tool names, argument schemas, and workflow constraints before dispatch. Execute mock tools against deterministic state and verify the resulting state. Record each attempt's model, latency, token usage, quota headers, validation result, routing decision, and final outcome. Keep schema-constrained responses and native tool calling in separate request modes because Groq's structured outputs documentation excludes tool use in that mode. All three cloud candidates share Groq, so a provider-wide outage or shared quota exhaustion requires a supported local path or an explicit stop. [Groq tool support](https://console.groq.com/docs/tool-use/overview) · [Structured outputs](https://console.groq.com/docs/structured-outputs)

The Ubuntu 24.04.5 LTS laptop is sufficient for that scope. It has four logical CPUs on an Intel Core i3-1005G1, 11 GiB RAM with about 3.7 GiB available at the initial inspection, and about 177 GiB free storage. The existing Ollama model runs on CPU. Sequential local inference, deterministic validation, trace processing, and a small classifier fit the practical experiment. Run the three larger models on the confirmed cloud Free plan.

## Proposed 14-day experiment and remaining blockers

1. **Days 1–3:** Pin a non-live BFCL subset and define small, stateful mock workflows. Start with roughly **60 tasks** across the two workloads. Preserve the exact case manifests, model IDs, request configuration, and scoring rules.
2. **Days 4–8:** Implement validators and a simulator. Pair clean and fault-injected executions, split by workflow family, and cap policies at one recovery attempt under equal time and token budgets. Inject rate limits and transport errors in the simulator to test recovery without exhausting real quota.
3. **Days 9–14:** Compare single-model baselines, same-model retry, fixed fallback, and failure-aware routing. Report paired outcome differences, recovery by failure class, invalid calls and side effects, total model attempts, provider errors, tokens, and end-to-end latency including failed attempts. Use a simple rule policy first. Evaluate a small classifier only when the development traces support a meaningful held-out comparison.

**Remaining technical validation** covers multi-turn recovery, realistic tool execution and state, tail latency on a larger workload, and the improvement attributable to adaptive routing. Qwen's changing failures and the shared Groq dependency limit what the smoke results establish about fallback reliability. The proposed sprint delivers a command-line runner and a reproducible comparison, with development awaiting explicit approval.

## Appendix A. Per-request measurements

A dash marks usage or timing the provider did not return. Cloud quota snapshots show daily requests remaining and minute tokens remaining, in that order. Reset values are the corresponding provider headers. [Local timing fields](https://docs.ollama.com/api/chat) · [Groq quota fields](https://console.groq.com/docs/rate-limits)

### Local run

| Case | Result | HTTP | Client ms | Input / output tokens | Load ms | Prompt evaluation ms | Generation ms |
|---|---|---:|---:|---:|---:|---:|---:|
| Basic deduction | Pass | 200 | 3,102.16 | 47 / 3 | 2,319.50 | 640.88 | 136.68 |
| State tracking | Pass | 200 | 790.34 | 73 / 2 | 0.87 | 719.06 | 66.30 |
| Discount, shipping, and tax | Wrong text | 200 | 6,690.18 | 84 / 80 | 3.55 | 800.33 | 5,880.20 |
| Prompt-only JSON | Pass | 200 | 2,199.68 | 78 / 21 | 0.92 | 757.45 | 1,435.11 |
| Exact instruction following | Wrong text | 200 | 904.52 | 62 / 6 | 1.78 | 566.40 | 332.69 |
| Tool selection | Wrong function | 200 | 4,900.82 | 220 / 34 | 1.91 | 2,573.56 | 2,321.19 |
| Typed tool arguments | Wrong tool arguments | 200 | 3,834.83 | 213 / 38 | 0.91 | 1,266.57 | 2,559.66 |
| Tool abstention | Unexpected tool call | 200 | 2,551.66 | 220 / 30 | 0.79 | 468.50 | 2,073.84 |
| Schema-constrained JSON | Pass | 200 | 1,542.36 | 78 / 21 | 1.18 | 73.99 | 1,461.38 |

### Cloud run 1

Reported usage was **3,899 input and 1,463 output tokens** across 26 responses with usage. The run passed **26/27** cases.

| Case | Model | Result | HTTP | Client ms | Input / output tokens | Reasoning tokens¹ | Remaining requests / tokens | Request / token reset |
|---|---|---|---:|---:|---:|---:|---:|---|
| Basic deduction | GPT-OSS 20B | Pass | 200 | 431.81 | 92 / 52 | 41 | 999 / 7,755 | 1m26.4s / 1.837s |
| Basic deduction | Qwen 27B | Pass | 200 | 263.18 | 61 / 44 | 39 | 999 / 7,844 | 1m26.4s / 1.17s |
| Basic deduction | GPT-OSS 120B | Pass | 200 | 541.79 | 92 / 29 | 18 | 999 / 7,501 | 1m26.4s / 3.742s |
| State tracking | GPT-OSS 20B | Pass | 200 | 719.23 | 119 / 99 | 89 | 998 / 7,688 | 2m52.8s / 2.34s |
| State tracking | Qwen 27B | Pass | 200 | 384.04 | 88 / 116 | 112 | 998 / 7,800 | 2m52.8s / 1.5s |
| State tracking | GPT-OSS 120B | Pass | 200 | 355.86 | 119 / 54 | 44 | 998 / 7,852 | 2m52.8s / 1.109s |
| Discount, shipping, and tax | GPT-OSS 20B | Pass | 200 | 531.53 | 130 / 66 | 54 | 997 / 7,771 | 4m19.2s / 1.717s |
| Discount, shipping, and tax | Qwen 27B | Pass | 200 | 476.62 | 103 / 162 | 154 | 997 / 7,781 | 4m19.2s / 1.642s |
| Discount, shipping, and tax | GPT-OSS 120B | Pass | 200 | 579.50 | 130 / 76 | 64 | 997 / 7,456 | 4m19.2s / 4.08s |
| Prompt-only JSON | GPT-OSS 20B | Pass | 200 | 448.01 | 124 / 51 | 26 | 996 / 7,824 | 5m45.6s / 1.319s |
| Prompt-only JSON | Qwen 27B | Pass | 200 | 317.60 | 94 / 78 | 58 | 996 / 7,854 | 5m45.6s / 3.119s |
| Prompt-only JSON | GPT-OSS 120B | Pass | 200 | 393.45 | 124 / 48 | 23 | 996 / 7,822 | 5m45.6s / 1.335s |
| Exact instruction following | GPT-OSS 20B | Pass | 200 | 349.42 | 108 / 42 | 26 | 995 / 7,840 | 7m12s / 1.2s |
| Exact instruction following | Qwen 27B | Pass | 200 | 336.81 | 77 / 77 | 68 | 995 / 7,845 | 7m12s / 1.162s |
| Exact instruction following | GPT-OSS 120B | Pass | 200 | 410.91 | 108 / 58 | 42 | 995 / 7,458 | 7m12s / 4.065s |
| Tool selection | GPT-OSS 20B | Pass | 200 | 587.05 | 183 / 35 | 8 | 994 / 7,675 | 8m38.4s / 2.437s |
| Tool selection | Qwen 27B | Pass | 200 | 355.93 | 395 / 35 | — | 994 / 7,478 | 8m38.4s / 3.915s |
| Tool selection | GPT-OSS 120B | Pass | 200 | 428.13 | 183 / 40 | 9 | 994 / 7,759 | 8m38.4s / 1.807s |
| Typed tool arguments | GPT-OSS 20B | Pass | 200 | 606.93 | 180 / 64 | 26 | 993 / 7,721 | 10m4.8s / 2.092s |
| Typed tool arguments | Qwen 27B | `tool_use_failed` | 400 | 271.59 | — | — | 993 / 7,463 | 10m4.8s / 4.027s |
| Typed tool arguments | GPT-OSS 120B | Pass | 200 | 652.51 | 180 / 54 | 7 | 993 / 7,766 | 10m4.8s / 1.755s |
| Tool abstention | GPT-OSS 20B | Pass | 200 | 522.26 | 183 / 39 | 29 | 992 / 7,718 | 11m31.2s / 2.114s |
| Tool abstention | Qwen 27B | Pass | 200 | 187.02 | 393 / 4 | — | 992 / 7,438 | 11m31.2s / 10.14s |
| Tool abstention | GPT-OSS 120B | Pass | 200 | 1,183.09 | 183 / 17 | 7 | 992 / 7,741 | 11m31.2s / 1.942s |
| Schema-constrained JSON | GPT-OSS 20B | Pass | 200 | 541.71 | 178 / 48 | 20 | 991 / 7,770 | 12m57.599s / 1.725s |
| Schema-constrained JSON | Qwen 27B | Pass | 200 | 718.75 | 94 / 24 | — | 991 / 7,744 | 12m57.599s / 1.92s |
| Schema-constrained JSON | GPT-OSS 120B | Pass | 200 | 382.78 | 178 / 51 | 23 | 991 / 7,746 | 12m57.599s / 1.905s |

### Cloud run 2, reproducibility check

Reported usage was **3,785 input and 1,473 output tokens** across 25 responses with usage. The run passed **25/27** cases.

| Case | Model | Result | HTTP | Client ms | Input / output tokens | Reasoning tokens¹ | Remaining requests / tokens | Request / token reset |
|---|---|---|---:|---:|---:|---:|---:|---|
| Basic deduction | GPT-OSS 20B | Pass | 200 | 557.78 | 92 / 52 | 41 | 990 / 7,873 | 14m24s / 952ms |
| Basic deduction | Qwen 27B | Pass | 200 | 323.92 | 61 / 44 | 39 | 990 / 7,904 | 14m24s / 720ms |
| Basic deduction | GPT-OSS 120B | Pass | 200 | 500.25 | 92 / 29 | 18 | 990 / 7,854 | 14m24s / 1.095s |
| State tracking | GPT-OSS 20B | Pass | 200 | 675.74 | 119 / 99 | 89 | 989 / 7,829 | 15m50.4s / 1.282s |
| State tracking | Qwen 27B | Pass | 200 | 278.16 | 88 / 119 | 115 | 989 / 7,868 | 15m50.4s / 990ms |
| State tracking | GPT-OSS 120B | Pass | 200 | 519.00 | 119 / 54 | 44 | 989 / 7,827 | 15m50.4s / 1.297s |
| Discount, shipping, and tax | GPT-OSS 20B | Pass | 200 | 513.70 | 130 / 66 | 54 | 988 / 7,818 | 17m16.8s / 1.365s |
| Discount, shipping, and tax | Qwen 27B | Pass | 200 | 770.70 | 103 / 162 | 154 | 988 / 7,735 | 17m16.8s / 1.987s |
| Discount, shipping, and tax | GPT-OSS 120B | Pass | 200 | 638.88 | 130 / 76 | 64 | 988 / 7,816 | 17m16.8s / 1.38s |
| Prompt-only JSON | GPT-OSS 20B | Pass | 200 | 611.28 | 124 / 51 | 26 | 987 / 7,810 | 18m43.2s / 1.425s |
| Prompt-only JSON | Qwen 27B | Pass | 200 | 548.46 | 94 / 78 | 58 | 987 / 7,736 | 18m43.2s / 10.2s |
| Prompt-only JSON | GPT-OSS 120B | Pass | 200 | 657.11 | 124 / 51 | 26 | 987 / 7,818 | 18m43.2s / 1.365s |
| Exact instruction following | GPT-OSS 20B | Pass | 200 | 551.16 | 108 / 42 | 26 | 986 / 7,793 | 20m9.6s / 1.552s |
| Exact instruction following | Qwen 27B | Pass | 200 | 395.36 | 77 / 77 | 68 | 986 / 7,804 | 20m9.6s / 1.47s |
| Exact instruction following | GPT-OSS 120B | Pass | 200 | 367.97 | 108 / 58 | 42 | 986 / 7,816 | 20m9.6s / 1.38s |
| Tool selection | GPT-OSS 20B | Pass | 200 | 339.88 | 183 / 35 | 8 | 985 / 7,718 | 21m36s / 2.114s |
| Tool selection | Qwen 27B | `tool_use_failed` | 400 | 414.17 | — | — | 985 / 7,486 | 21m36s / 3.855s |
| Tool selection | GPT-OSS 120B | Pass | 200 | 532.70 | 183 / 40 | 9 | 985 / 7,741 | 21m36s / 1.942s |
| Typed tool arguments | GPT-OSS 20B | Pass | 200 | 476.65 | 180 / 64 | 26 | 984 / 7,754 | 23m2.4s / 1.845s |
| Typed tool arguments | Qwen 27B | Pass | 200 | 431.03 | 375 / 63 | — | 984 / 7,547 | 23m2.4s / 3.397s |
| Typed tool arguments | GPT-OSS 120B | Pass | 200 | 458.35 | 180 / 54 | 7 | 984 / 7,762 | 23m2.4s / 1.785s |
| Tool abstention | GPT-OSS 20B | Pass | 200 | 479.74 | 183 / 39 | 29 | 983 / 7,718 | 24m28.8s / 2.114s |
| Tool abstention | Qwen 27B | Pass | 200 | 144.28 | 393 / 4 | — | 983 / 7,445 | 24m28.8s / 4.162s |
| Tool abstention | GPT-OSS 120B | Pass | 200 | 628.01 | 183 / 17 | 7 | 983 / 7,759 | 24m28.8s / 1.807s |
| Schema-constrained JSON | GPT-OSS 20B | Pass | 200 | 498.54 | 178 / 48 | 20 | 982 / 7,756 | 25m55.199s / 1.83s |
| Schema-constrained JSON | Qwen 27B | `json_validate_failed` | 400 | 327.50 | — | — | 982 / 7,744 | 25m55.199s / 1.92s |
| Schema-constrained JSON | GPT-OSS 120B | Pass | 200 | 443.18 | 178 / 51 | 23 | 982 / 7,764 | 25m55.199s / 1.77s |

¹ Reasoning tokens are included in the output token count.

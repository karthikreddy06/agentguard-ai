# AgentGuard AI Phase 6 report

8 December 2026, India Standard Time

**Status** Local v1.0.0 release candidate ready for review. The Docker dashboard and API are running on loopback. Research coverage advanced to **81/180 cloud pairs** and remains **60/60 local pairs**. The shared quota prevented further cloud measurements. Recorded total provider expenditure remains **₹0**.

| Deliverable | Status |
|---|---|
| Final application | Two non-root Docker services verified with the existing host Ollama and persistent SQLite |
| Research | One new development case measured. 99 exact missing pairs remain resumable. The earlier adaptive/fixed fallback tie stands. |
| Regression | 98 backend mocked tests, 10 Docker browser tests, 10 clean-copy mock-provider browser tests, Ollama live checks, and one bounded cloud case |
| Publication | Working-tree release candidate. No commit, push, tag, publication or public deployment. |
| Dashboard | [http://127.0.0.1:18080/](http://127.0.0.1:18080/) |
| API and Swagger | [Health](http://127.0.0.1:18000/health) · [Swagger](http://127.0.0.1:18000/docs) |

## 1. Implementation and deployment

The nine dashboard modules, model adapters, benchmark scorer and frozen routing behavior were retained. Phase 6 packages the API and multi-stage frontend, adds request body and Host validation, supports a mounted Groq secret, verifies state backup and restore, and supplies pinned dependency, CI and release artifacts.

Docker uses pinned image digests, non-root processes (API UID 1000, dashboard UID 101 here), read-only root filesystems, temporary scratch storage, dropped capabilities and no-new-privileges. The API runs one Uvicorn worker with a concurrency bound of 32. Nginx serves static assets and proxies same-origin API paths. The only writable application mount is owner-only SQLite storage with WAL. Health checks gate startup and both services use graceful stop settings with `unless-stopped` restart. Linux host networking reaches pre-existing Ollama on port 11434. Both Docker listeners bind only to IPv4 loopback and check Host headers.

The deployed database is an owner-only snapshot of the working evidence database taken after Phase 6 cloud continuation, plus local verification traces. The original database and Phase 5 review artifacts remain on disk. Default Docker Groq access is disabled. The optional overlay can read a backend-only file secret. Cloud continuation uses the original shared operational ledger.

| Checked property | Observed |
|---|---|
| Docker Engine / Compose | 29.1.3 / 2.40.3 |
| Image sizes reported by Docker | API 205 MB, dashboard 102 MB |
| Compose startup | 16.48 s first successful start, 16.70 s full rebuild, 6.57 s API-only rebuild and readiness |
| Health and restart | Both healthy after rebuild. API restart retained 198 prior traces at the pre-probe check. |
| Backup and restore | Restored owner-only file passed SQLite checks and served 198 traces and 141 fixed pairs through FastAPI. Seven table counts matched, including 81 cloud checkpoints and 367 research trials. |
| Provider connection | Docker Ollama probe succeeded with 29 input / 3 output tokens and 399.1 ms client time. Browser manual and adaptive local inference also passed. |
| Modifications to local models | Existing Llama 3.2 1B reused. No duplicate model or Ollama image downloaded. |

[Docker commands, configuration and restore instructions](../docs/OPERATIONS.md) · [Deployment metrics](phase6-deployment.json)

## 2. Baseline coverage and measured research

The shared rolling-day guard had space for 1,118 reserved tokens. The new `--case-id` option selected a pending development case using the existing reservation, lease and admission logic. GPT-OSS 20B passed `inventory-extract` in **597.011 ms** end to end, with schema and final-state checks passing. The provider reported 140 input and 34 output tokens. The charged amount was **₹0** and the equivalent list-price estimate was **$0.00003604**. The case reserved 935 tokens, leaving 183. No further pending case fit. The earliest active reservation is scheduled to expire at approximately 11:15:58 IST on 9 December. New work must use live headroom when resumed.

| Model | Development recorded | Held-out recorded | Total | Passed / measured | Pending | Upper reserved tokens for pending |
|---|---:|---:|---:|---:|---:|---:|
| GPT-OSS 20B | 22 | 6 | 28/60 | 25/28 | 32 | 48,798 |
| GPT-OSS 120B | 21 | 6 | 27/60 | 25/27 | 33 | 49,769 |
| Qwen 3.8 27B | 20 | 6 | 26/60 | 16/26 | 34 | 51,099 |
| Llama 3.2 1B | 36 | 24 | 60/60 | 25/60 | 0 | — |

The cloud remainder is 99 model/case pairs, at most 108 requests and 149,666 estimated reserved tokens. Its per-model case lists are under `remaining.pending_case_ids`. Failed scored pairs are included in coverage, attempt, usage and correctness aggregates. Missing reported usage stays unknown. A clean SQLite import from the Phase 2 records and Phase 6 portable seed reproduced 28/27/26 cloud coverage without inference. [Checkpoint and exact remaining pairs](phase6-baseline.json) · [Portable seed](phase6-baseline-seed.json)

Fixed baselines cover different case sets, so the percentages below do not estimate head-to-head effects across all 60 tasks.

| Model | Tool selection | Arguments | Final state | Median E2E | Reported input/output | Attempts missing usage |
|---|---:|---:|---:|---:|---:|---:|
| GPT-OSS 20B | 18/18 | 17/18 | 12/12 | 499 ms | 5,979 / 1,489 | 0 |
| GPT-OSS 120B | 17/18 | 17/18 | 11/11 | 564 ms | 5,839 / 1,754 | 0 |
| Qwen 3.8 27B | 9/17 | 9/17 | 8/11 | 301 ms | 6,638 / 788 | 10 |
| Llama 3.2 1B | 20/42 | 20/42 | 22/30 | 4,033 ms | 13,880 / 2,589 | 0 |

### All seven policies and source separation

The live development pilot used three cases per policy. Its nearest-rank p95 equals the maximum observation at that sample size. Recovery opportunities were not exercised by the successful single-attempt policies in this pilot. The replay columns are scripted controller comparisons, with 10 clean cases per split.

| Policy | Live dev success | Clean replay dev / held-out | Live E2E median / p95 ms | Live logical attempts | Live tokens in / out | Median decision ms | Equivalent USD per pass |
|---|---:|---:|---:|---:|---:|---:|---:|
| Always local | 1/3 | 7/10 · 6/10 | 4,723 / 7,273 | 3 | 533 / 90 | 1.861 | Unknown |
| Always GPT-OSS 20B | 3/3 | 9/10 · 10/10 | 380 / 591 | 3 | 544 / 119 | 0.800 | 0.00004511 |
| Always GPT-OSS 120B | 3/3 | 9/10 · 10/10 | 482 / 567 | 3 | 544 / 135 | 0.786 | 0.00009179 |
| Always Qwen | 2/3 | 9/10 · 10/10 | 319 / 393 | 3 | 848 / 77 reported | 4.603 | 0.0004932 known |
| Same-model retry | 3/3 | 9/10 · 10/10 | 559 / 604 | 3 | 544 / 119 | 3.346 | 0.00004511 |
| Fixed-order fallback | 3/3 | 9/10 · 10/10 | 490 / 612 | 3 | 544 / 119 | 3.267 | 0.00004511 |
| Failure-aware adaptive | 3/3 | 9/10 · 10/10 | 501 / 506 | 3 | 544 / 119 | 3.585 | 0.00004511 |

The live development cohort reported ₹0 spent for every policy and zero unintended changes. Qwen had one attempt with missing usage. The paired first-fault comparisons below hold initial model, input and failure constant across recovery policies. Runtime-valid recovery is counted per recovery attempt, while success is offline task completion across all trials.

| Cohort | Policy | Task success | Valid recovery | Logical attempts per pass | Median / p95 E2E ms |
|---|---|---:|---:|---:|---:|
| Development replay | Retry | 19/37 | 21/21 | 3.16 | 16.79 / 40.75 |
| Development replay | Fixed fallback | 27/37 | 29/29 | 2.52 | 17.03 / 91.00 |
| Development replay | Adaptive | 27/37 | 29/29 | 2.52 | 18.00 / 39.03 |
| Held-out replay | Retry | 18/32 | 18/18 | 2.78 | 18.37 / 32.18 |
| Held-out replay | Fixed fallback | 22/32 | 22/22 | 2.45 | 18.08 / 31.15 |
| Held-out replay | Adaptive | 22/32 | 22/22 | 2.45 | 18.28 / 36.56 |
| Development live-local | Retry | 0/3 | 0/0 | — | 2.04 / 2.16 |
| Development live-local | Fixed fallback | 2/3 | 2/3 | 3.00 | 1,464 / 1,762 |
| Development live-local | Adaptive | 2/3 | 2/3 | 3.00 | 1,447 / 1,713 |
| Held-out live-local | Retry | 0/2 | 0/0 | — | 1.82 / 1.83 |
| Held-out live-local | Fixed fallback | 0/2 | 0/2 | — | 1,666 / 1,685 |
| Held-out live-local | Adaptive | 0/2 | 0/2 | — | 1,615 / 1,661 |

- The replay detected or rejected **195/195** runtime-observable or budget scenarios and flagged **12/12** wrong-registered-tool cases only in offline scoring. Live-local detected **15/15** injected first provider failures. These results describe designed scenarios.
- Adaptive and fixed fallback both had development tool selection 14/22, typed argument correctness 12/22, schema compliance 12/12 and state correctness 23/28. In held-out replay, both had tool and argument correctness 16/25, abstention 6/7 and state correctness 18/22. No unintended state changes were recorded across 367 Phase 4 trial rows.
- Replay used 338 mock dispatches with unknown usage and equivalent cost. Fifteen live-local dispatches reported 2,397 input and 294 output tokens, including unsuccessful recoveries. Local equivalent USD is unknown. Actual recorded expenditure was ₹0.
- Across six development and five held-out replay families, the observed family-weighted adaptive/fixed difference was **0 percentage points** in each split. Versus retry, the differences were +14.07 pp on development (descriptive 95% interval +3.70 to +27.41) and +7.27 pp held out (0 to +14.55). Pair counts were 37 and 32 over 10 cases per split. Family clustering and reused fixtures limit the interpretation. The live-local cohort had too few families for intervals. Prior fixed local scoring had already used the full held-out benchmark.

The new fixed cloud measurement does not alter the paired comparisons. The clean-copy run reproduced all 347 replay outcomes, checks, failures and attempted actions with the frozen policy code. [Live pilot](phase3-development.json) · [Replay](phase4-replay/summary.json) · [Live-local](phase4-live-local/summary.json) · [Phase 4 statistical analysis](PHASE_4_REPORT.md)

### Research target assessment

| Target | Status | Evidence |
|---|---|---|
| At least 30% estimated equivalent cost-per-success reduction vs always-120B | **Insufficient evidence** | The three-case live pilot reached 50.86%, $0.00004511 vs $0.00009179. Adaptive and fixed fallback used GPT-OSS 20B with one call per task in that pilot. |
| Retain at least 95% of strong-model success | **Insufficient evidence** | The same live pilot had 3/3 each and 100% observed retention. No larger paired live comparison with always-120B was completed. |
| Routing overhead of 50 ms or less | **Achieved in measured workloads** | Recorded Phase 4 per-decision p95 was 2.431 ms replay and 1.244 ms live-local. Final Docker sandbox p95 was 2.604 ms across 30 decisions. |
| Actual provider expenditure ₹0 | **Achieved** | Confirmed Free-plan cloud and local runs recorded ₹0. Estimated equivalent USD is reported separately. |

## 3. Verification and performance

| Scope | Result |
|---|---|
| Host backend regression | 98 passed, 2 live deselected. Peak pytest RSS 83,520 KiB. |
| Native live smoke | Ollama passed at 948.9 ms. Standalone cloud smoke skipped because its reservation would exceed the remaining shared headroom. The bounded GPT-OSS 20B baseline supplied the live cloud check. |
| Final Docker browser suite | 10 passed in 14.0 s using Chrome 158. All nine modules verified at desktop, tablet and mobile sizes. Includes routing decisions, chart cohort separation, smoke inference, controlled simulation, evaluation start and CSV/JSON export. |
| Clean-copy run | Pinned Python and npm installs passed, `pip check` found no breaks, 98 mocked tests and 10 mock-provider browser tests passed, and Vite production build and fresh replay passed. |
| CI | GitHub Actions workflow was syntax-parsed locally and its install, build, mocked pytest, credential/evidence and browser commands were exercised without live provider credentials. Hosted execution awaits an approved push. |
| Swagger | Browser-rendered Swagger showed 35 operations for API v1.0.0. All 35 operations also returned successful responses during the sanitized example capture. |
| Security checks | Direct API rejected non-loopback Host (400), nginx rejected it (421), the body cap returned 413, and an outside Origin failed preflight. Existing quota and tool-isolation tests passed. |
| Dependency audit | npm audit and pip-audit returned no known vulnerabilities for the locked application dependencies. The container operating-system packages were not independently scanned. |

| Performance measurement | Observation |
|---|---|
| Docker proxy median / p95, 30 serial calls each | Health 3.83/4.61 ms, overview 9.06/20.60 ms, benchmark 5.67/7.55 ms, trend 21.15/43.23 ms, traces 9.93/18.22 ms |
| Docker sandbox routing | Decision p50 0.768 ms, p95 2.604 ms, maximum 3.207 ms, 30 recorded decisions |
| Docker resource sample | API 45.82 MiB of 384 MiB, nginx 5.70 MiB of 96 MiB. CPU sample after probes was 0.13% / 0.00%. These are point-in-time measurements. |
| Production assets | Entry JS 317.93 kB / 102.09 kB gzip. Chart chunk 461.83 kB / 132.09 kB gzip. CSS 20.24 kB / 5.34 kB gzip in the Docker build. |
| Final Chrome capture | 14 screenshots, zero uncaught page errors, page readiness median 117.8 ms (77.9–370.0 ms), sequential JS heap 8.1–31.1 MiB |
| Hardware | Intel Core i3-1005G1, 11 GiB RAM, CPU-only model inference |

API metrics include loopback HTTP and proxy overhead. The Docker probe values are laptop observations, not capacity or latency guarantees. [Container and API measurements](phase6-deployment.json) · [Browser profile](phase6-browser-profile.json) · [Final overview screenshot](phase6-screenshots/01-overview.png)

## 4. Security, cleanup and release readiness

- Credentials are validated at configuration load. The default Docker API environment contains no key. The optional overlay mounts a file readable by the API, while active requests use a fixed Groq origin and a loopback-only Ollama origin. Browser assets contain no credentials or provider configuration secrets.
- The application validates model eligibility, payloads and runtime limits before dispatch. Cooldowns and rolling reservation limits use the shared host ledger for cloud work. Runtime workflow tools use registered deterministic handlers. Model-generated code is not executed. Logs and metadata endpoints exclude prompt and generation content, raw provider errors and benchmark answers.
- Release checks scanned the repository candidate and compiled assets for the configured key, common credential formats and private database signatures. Original hashes, the Phase 3 freeze, BFCL attribution and benchmark file hashes were retained. No redistribution-restricted new benchmark source was imported.
- The Phase 5 review ZIP was readable with 20 entries, and its two extracted copies each contained 20 files. They are preserved and ignored along with the Phase 6 review ZIP, databases, virtual environments, local configuration, build output and installed dependencies. Required prior reports and original screenshots remain unchanged. No destructive cleanup was performed.
- The application remains a single-user local system. Host networking shares the network namespace with the laptop. The optional Groq overlay was validated as configuration only, with no live container cloud dispatch. Public deployment needs additional security and authorization controls.

### Documentation and release inventory

- [README](../README.md), [Architecture and Mermaid diagrams](../docs/ARCHITECTURE.md), [Operations](../docs/OPERATIONS.md), [API guide](../docs/API.md), and [OpenAPI schema](../docs/openapi.json), and [35 captured API examples](../docs/api-examples.json).
- [Reproducibility](../docs/REPRODUCIBILITY.md), [Evidence hashes](evidence.sha256), [Portfolio walkthrough and video script](../docs/PORTFOLIO.md), [Changelog](../CHANGELOG.md) and [v1.0.0 notes and checklist](../docs/RELEASE_v1.0.0.md).
- [GitHub Actions workflow](../.github/workflows/ci.yml), pinned dependencies and container definitions, and credential-free local CI commands.

The local release candidate is ready for review. Remaining research work is the quota-limited baseline and a larger paired live study. Publish, push and tag decisions remain pending approval.

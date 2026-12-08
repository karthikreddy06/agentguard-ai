# AgentGuard AI Phase 5 report

8 December 2026, India Standard Time

The nine dashboard modules use the existing FastAPI gateway and SQLite evidence database. Both services are running locally. Recorded provider expenditure for verification was **₹0**.

| Service | Address |
|---|---|
| Dashboard, production build preview | [http://127.0.0.1:5173/](http://127.0.0.1:5173/) |
| FastAPI health | [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) |
| FastAPI API documentation | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |

## Implemented pages

| Module | Functionality | Screenshot |
|---|---|---|
| Overview | Inference volume, offline task success, runtime recovery, latency, reported tokens, actual and equivalent cost, availability, coverage, trace links, and observed activity | [Overview](phase5-screenshots/01-overview.png) |
| Models | Declared modes and context, live discovery, split-specific coverage and correctness, latency, usage coverage, and per-model failures | [Models](phase5-screenshots/02-models.png) |
| Adaptive routing | Recent execution history and keyboard-selectable decisions with eligible and rejected models, reasons, failures, actions, and remaining budgets | [History](phase5-screenshots/03-routing.png) · [Execution flow](phase5-screenshots/10-routing-flow.png) |
| Evaluations | Benchmark provenance, task search, split and scenario filters, plan preview, policy selection, run progress, task checks, JSON/CSV downloads, and stored research trials | [Evaluations](phase5-screenshots/04-evaluations.png) |
| Failures | Runtime category counts, model breakdown, recovery by initial failure, links into traces, and natural versus injected outcomes and side effects in evaluation and research views | [Failures](phase5-screenshots/05-failures.png) |
| Policy comparison | Seven policy rows, cohort-specific measurements, paired differences and intervals, sample sizes, live versus replay selection, and target assessment | [Policy comparison](phase5-screenshots/06-policy-comparison.png) |
| Execution traces | Trace ID search, provider/model/policy/outcome and linked failure filtering, pagination, and trace timelines with routing links | [Explorer](phase5-screenshots/07-traces.png) · [Trace timeline](phase5-screenshots/11-trace-timeline.png) |
| Playground | Manual text, adaptive routing with budgets, JSON Schema, response inspection, and deterministic fault and tool simulations across five workflow families | [Simulated recovery](phase5-screenshots/08-playground.png) |
| Cost and quota | Actual INR and known equivalent USD, input/output counts, missing-usage counters, shared rolling headroom, captured provider reset headers, and pending coverage | [Cost and quota](phase5-screenshots/09-cost-and-quota.png) |

Additional Chrome captures show [tablet model analytics](phase5-screenshots/12-tablet-models.png), [the mobile overview](phase5-screenshots/13-mobile-overview.png), and [the light theme](phase5-screenshots/14-light-overview.png). The playground capture runs a labeled isolated simulation with zero live calls.

The screenshots capture the initial Phase 5 review build. The dark theme is the default. The browser retains theme and sidebar choices. Compact metrics, tooltips, skeletons, empty states, and recoverable errors share the same design tokens. Tables scroll inside their panels on smaller screens. Charts include the underlying measurements. Sidebar navigation and routing nodes support keyboard activation and visible focus.

## Architecture and integration

```text
frontend/
  src/main.tsx            Router, shell, query cache, theme, navigation
  src/api.ts              Typed request helper and API contracts
  src/ui.tsx              Shared fields, tables, data states and pagination
  src/charts.tsx          Lazy-loaded Recharts and equivalent data tables
  src/RouteFlow.tsx       Interactive execution and budget inspector
  src/pages/             Nine route modules
  src/style.css          Tailwind, responsive layout and theme tokens
  tests/                 Chrome tests, screenshots and profile capture
src/agentguard/
  api.py                 Dashboard mount and exact loopback CORS origins
  dashboard.py           Trace search, benchmark helpers and playground
  analytics.py           Stored research case filtering and pagination
  benchmarks/jobs.py     Optional bounded routed evaluation pilots
tests/test_dashboard.py  Dashboard API, quota, privacy, sandbox and evaluation checks
```

Vite proxies same-origin requests to loopback FastAPI. The client passes TanStack Query abort signals to fetch, uses a 20-second freshness window and a two-minute inactive cache, and disables automatic retries. Status polling is bounded to three minutes per selection, with a 1.5-second interval while a job is active and an explicit refresh control. Cancelling a browser request stops waiting. Already-dispatched requests can still finish and record a trace. Charts and routes are split into separate build assets.

| API | Dashboard use |
|---|---|
| `GET /health` and existing `/v1/analytics` routes | API readiness, operational metrics, quota, and offline benchmark coverage |
| `GET /v1/dashboard/trend`, `/v1/dashboard/traces` | Observed time buckets and category counts, paginated search backed by existing traces and routing records |
| `GET /v1/traces/{trace_id}`, `/v1/routing/history`, `/v1/routing/history/{id}` | Trace and routing inspection |
| `GET /v1/benchmarks`, `/v1/dashboard/benchmark-tasks`, `/v1/dashboard/evaluation-runs` | Catalog, public task metadata, persisted run list |
| `POST /v1/evaluations/plan`, `POST /v1/evaluations`, `GET /v1/evaluations/{id}`, `/v1/evaluations/{id}/results` | Budget preview, explicit dispatch, progress, scores, and downloads |
| `GET /v1/analytics/experiments`, `/v1/analytics/experiments/{id}`, `/v1/dashboard/historical-pilot` | Filtered replay and live-local trials and versioned historical live aggregates |
| `POST /v1/dashboard/playground`, `POST /v1/dashboard/sandbox` | Explicit model execution through existing adapters or isolated simulator execution |

Opening a page makes read-only data requests. The playground validates cloud confirmation server-side. Routed benchmark selection is bounded to one development or held-out pilot and reuses the existing scheduler, router, quota ledger, simulator, and offline scorer. Fixed-model evaluation remains available through its existing contract. The sandbox runs mock Groq and Ollama transports, starts from fixed in-memory state, and discards its temporary SQLite database.

The overview reports **140/240** measured fixed-model pairs, with **100 pending**. Task success uses offline checks, and routed recovery rates use the runtime-valid count divided by attempted recoveries. Unknown usage stays visible. Equivalent cost uses the recorded rate applied to reported usage, with actual INR separate. The adaptive and fixed fallback tie is derived from stored paired results for the selected cohort. The cost and success targets on the policy page still depend on the small historical live pilot. [Phase 4 evidence and limits](PHASE_4_REPORT.md)

## Initial review verification

| Check | Result |
|---|---|
| TypeScript and Vite | Production build passed |
| Chrome automation | 7 test groups passed in 20.0 s. All nine pages loaded at 1440×1000, 820×1000, and 390×844 without document-width overflow. |
| Browser behavior | Verified theme persistence, sidebar collapse and mobile navigation, agreement of charts and KPI counts with the API, trace search and pagination, interactive routing, cohort separation, and loading, empty, and retry states. |
| Playground and evaluations | Verified cloud confirmation rejection, live Ollama text and routed structured JSON, recovery from injected missing arguments, evaluation budget preview and completion, split filtering, and CSV/JSON downloads. |
| Backend regression | 96 mocked tests passed. Dashboard tests cover quota rejection, trace privacy, CORS, sandbox recovery and isolation, and a bounded routed pilot. |
| Live backend smoke | 2 passed. Ollama HTTP 200 at 7,502.9 ms, 36 input / 6 output tokens. Groq GPT-OSS 20B HTTP 200 at 504.3 ms, 141 input / 41 output tokens, and 999 upstream requests remaining at capture. |
| Reproduction | `npm --prefix frontend run build`, `npm --prefix frontend test`, `cd frontend && node tests/capture.mjs`, and `./.venv/bin/python -m pytest -q` are documented with the local start commands. |

The browser test launches a six-case injected provider-timeout pilot that makes zero inference calls. Browser playground checks add local inference traces to the evidence database. The separate Groq smoke test used a temporary test database. The application reported ₹0 expenditure, and read-only discovery from the running dashboard found all four registered models available.

## Bundle size, memory, and responsiveness

| Measurement | Observed |
|---|---|
| Production output, all served files | 851.73 kB uncompressed |
| Entry JavaScript | 316.41 kB / 101.12 kB gzip |
| On-demand chart module | 460.66 kB / 131.05 kB gzip |
| CSS | 17.31 kB / 4.65 kB gzip |
| Browser readiness across 14 captures | 286.9 ms median, 83.7–924.7 ms range |
| Desktop / mobile overview readiness | 669.8 ms / 741.4 ms |
| Chrome JavaScript heap | 10.0–27.7 MiB across captured views |
| Local service RSS at verification | Vite preview 108.5 MiB, FastAPI 69.2 MiB |
| Backend tests | Mocked peak RSS 82,476 KiB. Live peak RSS 70,812 KiB. |
| Existing Ollama runner | 1.5 GB model on 100% CPU, 4,096 context |

Readiness timing starts at the browser navigation and ends when the page heading is visible and its query skeletons have resolved. It excludes screenshot encoding and scripted interactions. CDP heap was sampled in a sequential Chrome session and includes retained application code and cached data. Service RSS is an operating-system observation. [Browser profile](phase5-browser-profile.json)

## Security and research integrity

- The browser bundle and proposed Phase 5 files passed a scan for the configured key and known credential formats. Trace reads and dashboard analytics omit private prompts, raw provider error bodies, model generations, and hidden answers. Playground results are visible only in their direct response UI. CSV escapes spreadsheet formula prefixes.
- FastAPI CORS accepts only the documented loopback frontend origins, with GET and POST. Both services bind to loopback. The existing cloud Free-plan gate and SQLite budgets remain active. Browser verification exercised a rejected cloud action and backend tests confirmed rate-limit admission without extra provider dispatch.
- Environment files, virtual environments, generated SQLite databases, browser test diagnostics, dependencies, and compiled frontend output are ignored. Bundled data hashes, the Phase 3 policy freeze, all 19 pre-Phase-4 evidence hashes, and the 11 Phase 4 artifacts verified. The npm dependency audit reported zero vulnerabilities.
- Phase 5 verification used local hosting, the existing model pool, and isolated simulated tools. The initial review build was left uncommitted.

## Limitations and next phase

- This build is a local, single-user application. Public deployment would require authentication, an explicit evidence distribution policy, and request and job isolation. Packaging the UI and API together is an appropriate Phase 6 step.
- Trace search and aggregate readers currently deserialize matching rows. Profile larger histories before adding indexes or precomputed projections. Routing history and the evaluation run picker expose recent windows.
- The 100 missing cloud measurements and modest policy samples still limit claims about effectiveness. Keep cohort, split, coverage, failed-attempt telemetry, and missing-data indicators in shared exports. A larger paired live-cloud evaluation should retain fixed fallback as a comparator.
- Rolling quota headroom and captured provider headers are separate measurements. Some provider usage and prices stay unknown, and the dashboard leaves cloud-baseline continuation to the existing CLI.

## Approved UI refinements

- Adaptive routing shows four compact metrics above the history table. The selected policy and latest 100 persisted executions define the sample for the execution count, runtime success, recovery success, and median route latency. Recovery counts include attempts after the initial route, with runtime-valid attempts in the numerator.
- The request and failure series use straight segments between observed buckets. Secondary copy, table headers and cells, and status labels have clearer contrast and type sizing in both themes.
- Wide tables retain all columns. On small screens the leading identifier remains visible while the table scrolls horizontally, with touch-sized arrow controls. The scroll region also supports keyboard focus.
- Recovery percentages in policy and failure comparisons include the valid-attempt numerator and attempted denominator. Measured zero, zero attempts, and unmeasured policy/cohort combinations are displayed distinctly.
- The policy rate chart compares measured task success or runtime validity with runtime-valid recovery. Switching the evidence source or cohort changes the chart and its detailed table together. Operational routing, historical live pilot, live-local experiment, and controlled replay use their own records.

### Final verification

| Check | Observed result |
|---|---|
| TypeScript and Vite production build | Passed. Vite 7.3.8 built in 4.01 s. The entry bundle was 317.93 kB (102.10 kB gzip) and the chart chunk was 461.83 kB (132.09 kB gzip). |
| Chrome browser suite | 10 passed in 21.9 s. The suite verified the nine routes at desktop, tablet and mobile widths, straight activity segments, policy-filtered routing counts, exact recovery samples, measured zero versus missing outcomes, and mobile access to every trace column. |
| Backend regression | 96 passed. |
| Live providers | 2 passed with HTTP 200. Ollama took 650.7 ms with 36 input / 6 output tokens. Groq GPT-OSS 20B took 508.6 ms with 141 input / 41 output tokens. Recorded provider spend was ₹0. |
| Research integrity | All pre-Phase-4 evidence and Phase 4 artifact checksums, frozen policy and benchmark hashes, and original Phase 5 captures and browser profile verified. |
| Security | The staged source, report assets, and served bundle passed credential checks. The npm audit returned zero vulnerabilities. |

The prior local processes exited during verification. Both services were restarted on the same loopback ports using the existing evidence database, and the final browser suite ran against those listeners.

Both services remain available for review. Phase 6 awaits approval.

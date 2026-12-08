# AgentGuard AI

**Evaluation-Driven Adaptive Routing and Reliability Platform for AI Agents**

AgentGuard measures where agent requests fail, compares fallback policies under reproducible conditions, and exposes the decision and its cost in an observability dashboard. It addresses a practical reliability problem. A model may return valid JSON while choosing the wrong tool, or a provider outage may make a retry waste the remaining budget. Operational validation and offline scoring give those failures distinct evidence.

| System | What it provides |
|---|---|
| LLMOps | Sanitized traces, model and policy comparison, latency, quota, reported tokens, actual expenditure and estimated equivalent cost |
| Agent evaluation | 60 pinned cases, isolated simulated workflows, seeded faults, held-out analysis, and JSON/CSV dashboard exports |
| Routing and recovery | Capability-aware selection, typed failures, guarded recovery, remaining budgets, seven comparable policies, and persisted explanations |

![AgentGuard dashboard overview](reports/phase6-screenshots/01-overview.png)

[Routing inspection](reports/phase6-screenshots/10-routing-flow.png) · [Policy evidence](reports/phase6-screenshots/06-policy-comparison.png) · [Mobile overview](reports/phase6-screenshots/13-mobile-overview.png)

## Architecture

```mermaid
flowchart LR
    Browser["React dashboard"] --> API["FastAPI gateway"]
    CLI["CLI and benchmark runner"] --> Core["Dispatch, validation and quotas"]
    API --> Core
    Core --> Ollama["Host Ollama"]
    Core --> Groq["Groq Free-plan opt-in"]
    Core --> State["SQLite traces and reservations"]
    API --> Eval["Evaluation jobs and sandbox"]
    Eval --> Core
    Eval --> Score["Offline scoring"]
    Reference["Pinned reference answers"] --> Score
    Score --> State
```

The backend uses Python 3.12, FastAPI, HTTPX, Pydantic, SQLite, and Uvicorn. The frontend uses React, TypeScript, Vite, Tailwind CSS, TanStack Query, Recharts, and Lucide. Docker packages the API and a static nginx frontend. Pytest and Playwright verify the Python and browser flows. [Architecture and seven diagrams](docs/ARCHITECTURE.md)

### Models and policies

| Model | Provider | Registry role |
|---|---|---|
| `openai/gpt-oss-20b` | Groq | Primary tool-capable candidate |
| `openai/gpt-oss-120b` | Groq | Strong baseline and alternate |
| `qwen/qwen3.8-27b` | Groq | Experimental candidate |
| `llama3.2:1b` | Ollama | CPU-friendly local extraction baseline |

Policies are always-local, always GPT-OSS 20B, always GPT-OSS 120B, always Qwen, same-model retry, fixed-order fallback, and failure-aware adaptive. Adaptive recovery uses typed failures and validated request capabilities. Provider-wide outages exclude dependent models, and a safe independent local fallback is only eligible when the task permits it. The default routing budget permits one recovery per failed step.

### Research results

| Observation | Measured result |
|---|---|
| Fixed cloud baseline | 81/180 pairs measured, 99 pending under the shared quota |
| Fixed local baseline | 60/60 pairs measured |
| Controlled replay, adaptive and fixed fallback | Both 27/37 development and 22/32 held-out fault trials |
| Live-local recovery | Both 2/3 development and 0/2 held-out trials |
| Cost and success pilot | 50.86% lower equivalent cost per success and 3/3 completions for adaptive and 120B on three live development cases |
| Provider expenditure | ₹0 across recorded experiments |

The live pilot is too small to establish general cost or reliability gains. Controlled replay uses prescribed responses and supports a comparison of controller behavior. Live-local faults use the real local model for recovery. Recovery and task correctness have separate denominators. Dataset splits are family-based. The 30 BFCL cases come from a pinned non-live Python subset, and 30 cases use original deterministic workflows. [Phase 6 results and limitations](reports/PHASE_6_REPORT.md) · [Paired Phase 4 evidence](reports/PHASE_4_REPORT.md)

## Docker quick start

On Linux, Docker Compose can reuse the existing host Ollama listener on `127.0.0.1:11434`.

```bash
install -d -m 700 .agentguard/docker-data
AGENTGUARD_UID="$(id -u)" AGENTGUARD_GID="$(id -g)" docker compose up --build -d --wait
docker compose ps
```

Open [the Docker dashboard](http://127.0.0.1:18080/) and [Swagger UI](http://127.0.0.1:18000/docs). The default Docker deployment runs local inference only and uses a separate SQLite file. A new file begins with empty operational history. To review a controlled copy of an existing database, use the SQLite backup tool before startup.

```bash
docker compose logs -f api dashboard
docker compose build
docker compose stop
docker compose start
```

[Docker and backup guide](docs/OPERATIONS.md) explains filesystem ownership, model availability, optional Groq support, startup and restart controls, and deployment boundaries.

## Local development

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements/dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
npm --prefix frontend ci
.venv/bin/python -m uvicorn agentguard.api:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Run `npm --prefix frontend run dev` in a second terminal and open [the local preview](http://127.0.0.1:5173/). Use the installed `llama3.2:1b` model. Groq inference requires a backend credential and confirmation of Free-plan access. [Configuration template](.env.example)

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/v1/infer \
  -H 'Content-Type: application/json' \
  -d '{"model":"llama3.2:1b","messages":[{"role":"user","content":"Reply with READY."}],"max_output_tokens":32}'
.venv/bin/python -m agentguard.cli models
```

[API guide, schemas, curl and Python examples](docs/API.md)

## Testing and reproduction

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend run build
PATH="$PWD/.venv/bin:$PATH" bash tools/ci_browser.sh
.venv/bin/python tools/verify_release.py --working-tree
sha256sum -c reports/evidence.sha256
```

The CI browser harness uses disposable data and mock providers. With a populated deployment and host Ollama, the same browser tests can verify the running application through `AGENTGUARD_BROWSER_URL=http://127.0.0.1:18080 npm --prefix frontend test`. The optional live pytest tests generate one small local and cloud request when their prerequisites are enabled. [Seeded replay, baseline checkpoint import, and portable evidence](docs/REPRODUCIBILITY.md)

## Repository map

```text
src/agentguard/       API, providers, runtime validation, routing, benchmarks and SQLite
frontend/           Dashboard, browser tests, production Dockerfile and nginx config
tools/              Reproduction, integrity checks, backup and CI browser fixtures
reports/            Sanitized measurements, checksums and dashboard screenshots
docs/               Architecture, API, operations, research and portfolio guides
requirements/       Verified Python dependency versions
.github/workflows/  Credential-free regression workflow
```

## Limits and attribution

The default deployment is a single-user loopback service. A public service would need authentication, tenant isolation, abuse controls and a separate review. Partial token usage and equivalent cost stay visible as unknown. Workflow tools use fixed handlers and in-memory state. Internal provider output and benchmark answers are absent from operational traces. A larger independent paired live evaluation and better historical query indexing at scale are future work.

The hardened v1.0.0 Docker images use patched Alpine 3.24 runtime packages. The release scan recorded zero OS-package findings on both images. [Security scan, package versions and scope](docs/SECURITY.md)

AgentGuard's own source and documentation are licensed under the [MIT License](LICENSE). The bundled BFCL data retains its upstream Apache-2.0 license, attribution and exact source hashes. The measured BFCL results use a custom adapted subset. [BFCL attribution](src/agentguard/benchmarks/data/BFCL-ATTRIBUTION.txt) · [BFCL license](src/agentguard/benchmarks/data/BFCL-LICENSE.txt) · [Manifest](src/agentguard/benchmarks/data/manifest.json) · [v1.0.0 release notes](docs/RELEASE_v1.0.0.md)

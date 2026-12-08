# AgentGuard AI v1.0.0 release notes

AgentGuard AI v1.0.0 is a local release for single-user LLMOps, agent evaluation, and bounded model routing and recovery.

## Feature inventory

| Area | Included |
|---|---|
| Inference | Registered model catalog, direct and adaptive inference, validated structured replies and native tool proposals |
| Routing | Seven policies, typed failure handling, one recovery per failed step, provider eligibility, budgets and decision history |
| Evaluation | Pinned 60-case benchmark, held-out filtering, deterministic simulation, fault injection, planned jobs and portable resumable baseline |
| Observability | Nine dashboard modules, search, model/policy comparison, recorded latency and quota, and CSV/JSON evaluation export |
| Distribution | Two local Compose services, existing host Ollama, opt-in file secret, pinned dependencies and images |
| Verification | Mocked and live checks, credential-free Playwright harness, evidence integrity, and consistent SQLite backup and restore |
| Documentation | API guide and OpenAPI schema, seven architecture diagrams, operations, reproducibility and a recruiter-oriented walkthrough |

## Findings and constraints

The fixed cloud baseline covers **81/180 pairs**, with **99 pending**. The local baseline covers 60/60. In paired replay, adaptive and fixed fallback tied at 27/37 development and 22/32 held-out. The live-local comparison also tied. Evidence for the cost reduction and success retention targets remains insufficient. Recorded actual provider expenditure was **₹0**.

The service is local-only by default and intended for a trusted single user. Baseline continuation still depends on Free-plan quotas. Model availability and measured usage vary with the provider. Runtime validation detects schema or workflow invariants, and the offline scorer separately identifies benchmark correctness.

## Licensing and container security

The project uses the [MIT License](../LICENSE). The bundled BFCL subset retains the upstream [Apache-2.0 data license](../src/agentguard/benchmarks/data/BFCL-LICENSE.txt) and [attribution](../src/agentguard/benchmarks/data/BFCL-ATTRIBUTION.txt).

The runtime images were rebuilt with patched Alpine 3.24 packages. The API uses SQLite 3.54.1 and OpenSSL 3.5.10. The slim nginx image omits unused XML modules. The same Trivy database reported **54 to 0 High** findings in the API image and **13 to 0 High** in the dashboard image, with zero remaining OS-package findings across all severities in either scan. [Patch availability, package inventory, mitigations and scan limits](SECURITY.md)

## Verification

- 98 mocked backend tests passed on Ubuntu and on the rebuilt Alpine API image. A live Ollama smoke test passed. The cloud smoke test was skipped to preserve the shared quota and ₹0 expenditure.
- The production build succeeded. All 10 browser tests passed against the rebuilt Compose deployment.
- Research checksums, BFCL attribution, and credential and private-artifact checks passed.

## Future roadmap

1. Complete the missing baseline pairs within the existing shared quota. Expand paired live-cloud evaluations with enough independent families and preregistered comparisons.
2. Plan indexed history analysis or a larger job store if measurements identify scaling limits.
3. Design authentication, operation authorization, tenant isolation and data retention before any public service.
4. Consider learned routing only when data suffices for a family-separated evaluation. Retain deterministic policies as controls.

## Release checklist

- [x] Verify locked production build and the two Compose health checks on Linux.
- [x] Verify mocked backend regression, Docker browser suite, local provider behavior and bounded cloud checkpoint.
- [x] Verify evidence checksums, original assets, secrets, and packaged dependency audits.
- [x] Verify online backup, restore consistency and persistence through restart.
- [x] Prepare guidance and a sanitized review ZIP.
- [x] Confirm project licensing and rescan the hardened runtime images.
- Hosted regression must pass on the exact release commit before creating the tag and publishing. [GitHub Actions verification](https://github.com/karthikreddy06/agentguard-ai/actions/workflows/ci.yml)

See the [final verification report](../reports/PHASE_6_REPORT.md) for timings, quotas, limitations and evidence links.

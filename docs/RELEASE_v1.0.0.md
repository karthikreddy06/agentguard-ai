# AgentGuard AI v1.0.0 release notes

**Status** Local release candidate awaiting review. Git history, remote branches, tags, and GitHub releases remain at their prior approved state.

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

The fixed cloud baseline covers 81/180 pairs and the local baseline covers 60/60. In paired replay, adaptive and fixed fallback tie at 27/37 development and 22/32 held-out. The live-local comparison also ties. The three-case cost and success pilot does not justify general claims. Recorded provider spending was ₹0.

The service is local-only by default and intended for a trusted single user. Baseline continuation still depends on Free-plan quotas. Model availability and measured usage vary with the provider. Runtime validation detects schema or workflow invariants, and the offline scorer separately identifies benchmark correctness. BFCL attribution and the data license ship with the selected subset. The repository has no separately declared overall source license.

## Future roadmap

1. Complete the missing baseline pairs within the existing shared quota. Expand paired live-cloud evaluations with enough independent families and preregistered comparisons.
2. Plan indexed history analysis or a larger job store if measurements identify scaling limits.
3. Design authentication, operation authorization, tenant isolation and data retention before any public service.
4. Consider learned routing only when data suffices for a family-separated evaluation. Retain deterministic policies as controls.

## Review checklist

- [x] Verify locked production build and the two Compose health checks on Linux.
- [x] Verify mocked backend regression, Docker browser suite, local provider behavior and bounded cloud checkpoint.
- [x] Verify evidence checksums, original assets, secrets, and packaged dependency audits.
- [x] Verify online backup, restore consistency and persistence through restart.
- [x] Prepare guidance and a sanitized review ZIP.
- [ ] Review and approve Phase 6 changes.
- [ ] Run the hosted GitHub workflow after approval permits pushing.
- [ ] Approve the release tag, repository license decision if applicable, and publication.

See the [final verification report](../reports/PHASE_6_REPORT.md) for timings, quotas, limitations and evidence links.

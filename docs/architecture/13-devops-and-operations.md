# 13 — DevOps and Operations

## CI/CD flow

<!-- mermaid:cicd-pipeline.mmd -->
```mermaid
%% CI/CD - GitHub Actions to Azure Container Apps with Bicep IaC
flowchart LR
    classDef step fill:#0078d4,stroke:#005a9e,color:#fff
    classDef gate fill:#f7b500,stroke:#a87b00,color:#000
    classDef env fill:#107c10,stroke:#0b5a0b,color:#fff
    classDef bad fill:#c50f1f,stroke:#8a0a15,color:#fff

    dev["Developer<br/>feature branch"]:::step --> pr["Pull request<br/>CODEOWNERS review"]:::gate

    subgraph ci["CI - every PR"]
        lint["Lint + type check<br/>ruff, mypy, eslint, tsc"]:::step
        unit["Unit tests<br/>pytest, vitest"]:::step
        integ["Integration tests<br/>Postgres + Azurite in containers"]:::step
        evalr["Eval gate<br/>F1 on golden set must not drop"]:::gate
        sast["Security scans<br/>CodeQL, pip-audit, npm audit,<br/>secret scan, Bicep what-if"]:::gate
        build["Build images<br/>SBOM + cosign sign"]:::step
    end

    pr --> lint --> unit --> integ --> evalr --> sast --> build
    build --> merge["Merge to main"]:::gate
    merge --> acr["Push to ACR<br/>immutable tag = git sha"]:::step
    acr --> stg["Deploy staging<br/>Bicep + new revision"]:::env
    stg --> smoke["Smoke + E2E tests<br/>Playwright"]:::gate
    smoke --> approve["Manual approval<br/>change record"]:::gate
    approve --> prod["Deploy prod<br/>new revision, 10% traffic"]:::env
    prod --> watch["Watch SLOs 30 min<br/>error rate, latency, DLQ"]:::gate
    watch -- "healthy" --> full["Shift 100% traffic"]:::env
    watch -- "unhealthy" --> rb["Rollback<br/>traffic to previous revision"]:::bad
```
<!-- /mermaid -->

## Source control

- GitHub, trunk-based development: short-lived feature branches and PRs into `main`.
- Branch protection: one review (CODEOWNERS), all checks green, signed commits, linear history.
- Conventional Commits; release tags `vMAJOR.MINOR.PATCH`.

## Automated testing

| Level | Tooling | Scope |
|---|---|---|
| Unit | pytest, vitest | Transform ops, validation rules, state machine, RBAC rules |
| Contract | Schemathesis on the OpenAPI spec | API matches its spec |
| Integration | Testcontainers (Postgres, Azurite), LLM port stubbed with recorded responses | Pipeline end to end |
| **Evaluation** | Eval harness on the golden dataset | Per-field F1; **the PR fails if F1 drops more than 0.5 points** |
| E2E | Playwright against staging | Upload → review → approve → export |
| Load | k6 (before major releases) | API p95 and worker throughput |
| Security | CodeQL, pip-audit, npm audit, secret scanning, container scan | Every PR |

## Build and release

- One Docker image per app (`web`, `app` used for both api and worker). Tag = git SHA; SBOM generated; signed with cosign.
- GitHub Actions authenticates to Azure with **OIDC federation**, so there are no stored cloud secrets.
- Deploy: Bicep `what-if` → apply → new Container Apps **revision** → 10% traffic canary → 30-minute SLO watch → 100%.

## Rollback

- App: shift traffic back to the previous revision (seconds). Previous revisions are kept for 7 days.
- DB: migrations follow **expand → migrate → contract** (Alembic), so the previous app version keeps working. Contract steps ship one release later.
- Bad mapping: retire the mapping version; affected cases re-run with the previous version or manual mapping.

## Configuration management

- 12-factor: config through environment variables injected from Key Vault references.
- Feature flags (Azure App Configuration) for risky features, for example auto-accept above a confidence threshold.
- The target schema, validation thresholds and prompt templates are versioned config files in the repo.

## Observability

| Signal | Tooling | Key items |
|---|---|---|
| Traces | OpenTelemetry → App Insights | One trace per job across API → queue → worker → LLM |
| Metrics | OTel metrics | Jobs/min, step duration, queue depth, DLQ count, LLM latency/tokens/errors, rows flagged %, F1 per release |
| Logs | structlog JSON → Log Analytics | Correlated by `trace_id`, `job_id`; no client data |
| Dashboards | Azure Workbooks | Pipeline health, onboarding throughput, LLM cost |

## SLOs and alerting [ASSUMPTION]

| SLO | Target | Alert |
|---|---|---|
| API availability (business hours) | 99.9% | Burn rate > 2× over 1 h |
| Job completion < 10 min for ≤ 1M rows | 95% | p95 above target for 30 min |
| DLQ messages | 0 | Any message → page on-call |
| LLM error rate | < 5% | Circuit open → notify |

## Incident management

- Alerts → Azure Monitor action group → on-call (PagerDuty/Teams) [ASSUMPTION — NT tooling].
- Runbooks in the repo: DLQ replay, LLM outage, Postgres failover, bad mapping rollback, key rotation.
- Blameless post-incident review within 5 working days; action items tracked.

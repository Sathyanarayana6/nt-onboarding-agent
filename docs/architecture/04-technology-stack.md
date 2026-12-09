# 04 — Technology Stack

Every choice below is **[REC]** unless marked otherwise.

| Concern | MVP | Production (Azure) | Justification |
|---|---|---|---|
| Frontend | React 18 + TypeScript, Vite, AG Grid Community | Same, served as static files from a Container App behind Front Door | Grid-heavy review UI; AG Grid handles 100k-row virtual scrolling |
| API | Python 3.12, FastAPI, Pydantic v2 | Same | Python has the strongest data tooling (Polars, openpyxl); Pydantic gives typed request validation and an OpenAPI spec |
| Worker | Same codebase; `python -m app.worker` | Same image, different command | One codebase and one set of types; no contract drift |
| Data processing | Polars (lazy, streaming) | Same | Columnar, multi-threaded, processes files larger than memory; faster than pandas |
| LLM | Claude via Anthropic API (dev), structured outputs | Claude via **Microsoft Foundry** (Azure-hosted option), private endpoint for the network path | Strong structured-output and reasoning quality [ASSUMPTION — verify with eval]. Anthropic is an independent processor, so only masked samples are sent (ADR-007) |
| Database | PostgreSQL 16 (container) | Azure Database for PostgreSQL Flexible Server, zone-redundant HA | Relational integrity for reviews and approvals; JSONB for mapping documents (ADR-003) |
| Queue | Postgres `jobs` table with `FOR UPDATE SKIP LOCKED` | Azure Service Bus Premium (sessions, DLQ) | MVP needs no extra infrastructure; production needs dead-lettering, private endpoints and KEDA scaling (ADR-004) |
| Object storage | Azurite (Blob emulator) | Azure Blob Storage, GRS, immutability policy | Raw files are evidence and must be write-once |
| Identity | Entra ID dev tenant (or local JWT stub) | Microsoft Entra ID, OIDC + PKCE, app roles | NT's corporate IdP [ASSUMPTION]; standards-based (ADR-006) |
| API gateway | none | Azure API Management (internal) | JWT validation, rate limits, versioning, request size limits |
| Edge | none | Azure Front Door Premium + WAF | TLS, OWASP rules, Private Link to origin |
| Compute | Docker Compose | Azure Container Apps (internal environment, VNet) | Containers without running Kubernetes; KEDA built in (ADR-005) |
| Secrets | `.env` (git-ignored) | Azure Key Vault + managed identities | No secrets in code or pipelines |
| Observability | structlog JSON logs | OpenTelemetry → Azure Monitor / Application Insights | Vendor-neutral instrumentation |
| IaC | n/a | Bicep (modules per resource), `what-if` in PRs | Azure-native, no state file to manage |
| CI/CD | GitHub Actions | GitHub Actions + environments + OIDC federation to Azure | No long-lived cloud credentials |
| Testing | pytest, vitest, Playwright, Testcontainers | Same + load test (k6) | |
| Code quality | ruff, mypy (strict), eslint, import-linter | Same | import-linter enforces module boundaries |

## Considered and not chosen

| Option | Why not |
|---|---|
| Java/Spring Boot | Fine for enterprise use, but Python's data and LLM tooling is a better fit for this workload |
| MongoDB / Cosmos DB | Review and approval data is relational and needs transactions; JSONB covers the flexible parts |
| Redis + Celery | An extra moving part; the Postgres queue is enough for the MVP, and Service Bus is better for production |
| AKS | More control than needed; a higher operational burden (ADR-005) |
| Azure OpenAI only | Valid alternative. Model choice sits behind the LLM port; Claude chosen for structured mapping quality [ASSUMPTION — validate with the eval harness] |
| Snowflake as primary store | Good for the downstream analytics NT uses [FACT: NT posts Snowflake roles]; not needed for transactional review state |

# 15 — Architecture Decisions

| ADR | Title | Status | Area |
|---|---|---|---|
| [ADR-001](adr/ADR-001.md) | Modular monolith with an async worker, not microservices | Accepted | Architecture style |
| [ADR-002](adr/ADR-002.md) | The LLM proposes the mapping; deterministic code transforms rows | Accepted | Core design / AI |
| [ADR-003](adr/ADR-003.md) | PostgreSQL as the system of record (JSONB for mappings) | Accepted | Database |
| [ADR-004](adr/ADR-004.md) | Async jobs: Postgres queue (MVP), Azure Service Bus (production) | Accepted | Communication |
| [ADR-005](adr/ADR-005.md) | Azure Container Apps instead of AKS | Accepted | Compute / deployment |
| [ADR-006](adr/ADR-006.md) | Entra ID OIDC, app-role RBAC and maker-checker | Accepted | Authentication / authorization |
| [ADR-007](adr/ADR-007.md) | Claude via Microsoft Foundry, masked samples only, data boundary to confirm | Proposed (needs data-protection and model-risk approval, Q-7) | Cloud service / AI |
| [ADR-008](adr/ADR-008.md) | Human approval required before go-live | Accepted | Governance / scalability of review |

Statuses: **Proposed** (awaiting a decision), **Accepted**, **Superseded by ADR-xxx**.

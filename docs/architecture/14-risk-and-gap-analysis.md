# 14 — Risk and Gap Analysis

## Risk register

Severity = impact × likelihood (High / Medium / Low).

| ID | Category | Risk | Impact | Severity | Mitigation |
|---|---|---|---|---|---|
| R-01 | Architecture / quality | The LLM proposes a wrong mapping (for example it swaps trade and settle dates) and it applies to every row | Wrong client history, reporting errors | **High** | First-use mapping approval (ADR-008); validation rules catch date order; eval gate; mapping reuse only after approval |
| R-02 | Requirements | NT target schema unknown (Q-1) | Rework of mapping, validation and export | **High** | Target schema as versioned config; adapter for the export format |
| R-03 | Security | Prompt injection via cell text | Manipulated mapping | Medium | Data-not-instructions prompt; schema + allow-listed ops; no tools; human approval |
| R-04 | Security / privacy | Client data reaches the LLM or logs | Regulatory breach, client trust | **High** | Masking of every string column by default, 20-row cap, log redaction. Anthropic is an independent processor for Claude in Foundry [FACT], so masking is the control; hosting option and retention terms confirmed under Q-7 |
| R-05 | Compliance | Model-risk governance does not approve Claude | Delays go-live | Medium | LLM port allows swap to Azure OpenAI; eval harness provides evidence for the approval case |
| R-06 | Performance | 5M-row XLSX exhausts worker memory | Job failures | Medium | Convert to Parquet first; streaming; row cap; bigger workload profile for large files |
| R-07 | Operational | Silent DLQ growth | Stuck onboardings | Medium | DLQ alert on any message; replay runbook |
| R-08 | Data | `staged_row` grows without bound | Cost, slow queries | Low | Partitioning + retention drop |
| R-09 | Infrastructure | Single region | Hours of downtime in a regional outage | Low (internal tool) | Documented DR (RTO 4 h, RPO 15 min); game-day tests |
| R-10 | Vendor lock-in | Azure-specific services | Migration cost | Low | Ports/adapters; standard Postgres; OCI containers; NT already on Azure |
| R-11 | Operational | Analysts over-trust high-confidence rows ("automation bias") | Errors slip through | Medium | Random sampling of `OK` rows for review (for example 2%); measure catch rate |
| R-12 | Integration | Reporting-platform interface undefined (Q-6) | Export rework | Medium | Export behind a sink port; manifest + checksums |
| R-13 | Cost | LLM token spend on re-runs | Budget overrun | Low | Mapping reuse; token budget per file; cost dashboard |
| R-14 | Technical debt | MVP shortcuts (PG queue, auth stub) leak into production | Weak security | Medium | Adapters swapped by config; production checklist in CI (fails if the stub auth is enabled) |

## Gaps (missing requirements)

All open questions Q-1 … Q-8 are in [02-requirements-analysis.md](02-requirements-analysis.md#d-missing-requirements-and-open-questions). The architecture is designed so that each answer changes **configuration or one adapter**, not the structure.

## Lead Architect review (Phase 13 checklist)

| Check | Result | Evidence |
|---|---|---|
| All requirements addressed or marked unresolved | ✅ | FR-1…13 map to components in 07; NFRs in 12/13; open items Q-1…Q-8 |
| Every major component has a clear responsibility | ✅ | 07 component table |
| Dependencies documented | ✅ | 06 communication table, 07 dependency rules, 10 integrations |
| Data flows understandable | ✅ | 09 data-flow diagram with sensitive boundaries |
| All external integrations represented | ✅ | Entra ID, Foundry, Reporting Platform, M365 in 05/06/10. Foundry is drawn as an external processor (TB5) |
| Security boundaries identified | ✅ | TB1–TB4 in 11 |
| Scalability and availability addressed | ✅ | 12; numbers explicitly assumptions |
| Failure scenarios considered | ✅ | Sequence 3 (LLM failure), DLQ, circuit breaker, DR |
| Deployment realistic | ✅ | Standard Azure landing-zone services; Bicep; three environments |
| Technology selections justified | ✅ | 04 + ADRs |
| No unnecessary complexity | ✅ | No microservices, no Kubernetes, no streaming platform, no Redis |
| Diagrams match the text | ✅ (after fixes) | First pass found gaps: the sequence and data-flow diagrams transformed rows with an unapproved mapping, the outbox was missing from the schema and diagrams, the API had no case resource, and the LLM was drawn inside the tenant. All fixed. Component names in the diagrams were checked against the 06/07 tables by script; flows were checked by reading |
| Diagrams match the codebase | ⚠️ n/a | No code yet. Re-run this check after the MVP is built |

**Verdict:** ready for architecture-board review as a **target design**. Blockers before production: Q-1 (target schema), Q-3 (PII), Q-7 (data-protection and model-risk approval of Claude in Foundry).

**How the diagrams were checked:** each Mermaid diagram was parsed and rendered with mermaid 11.4.1 in a browser. One error was found and fixed: a `;` inside a sequence-diagram note.

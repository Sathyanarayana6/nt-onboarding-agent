# 03 — Architecture Overview

## 1. Recommended style

**A modular monolith using hexagonal (ports-and-adapters) structure, plus one asynchronous worker process built from the same codebase.** [REC]

- **One deployable codebase**, two process types: `api` (HTTP) and `worker` (pipeline jobs).
- **Domain modules** have explicit interfaces: Ingestion, Profiling, Mapping, Transform, Validation, Scoring, Review, Export, Audit, Evaluation. A module may only call another module's public interface, and this is enforced with import-linter in CI.
- **Ports and adapters**: storage, queue, LLM, identity and the reporting sink sit behind interfaces. The MVP and production swap adapters (a Postgres queue becomes Service Bus; the Anthropic API becomes Foundry). The domain code does not change.
- **Audit and outbox inside the database**: every state change writes an audit event in the same transaction. Work to be queued is written to an `outbox` table in that same transaction, and a relay publishes it to the queue (transactional outbox). This gives auditability and no lost jobs without distributed transactions.

## 2. Why

| Driver | How this style serves it |
|---|---|
| One team, one bounded context (onboarding data preparation) | Microservices would add network, deployment and data-consistency cost with no team-scaling benefit |
| Long-running, bursty batch work (parsing 1M-row files, LLM calls) | Handled by a separate worker process that scales on queue depth, so the API stays responsive |
| Strong consistency for review decisions and approvals | One relational database; ACID transactions; no distributed sagas |
| Interview and portfolio clarity | Clean module boundaries are easy to explain and test |
| Future growth | A module (for example Validation) can be extracted behind its existing port if load or ownership ever demands it |

## 3. Alternatives considered

| Option | Verdict | Reason |
|---|---|---|
| Plain monolith with no module boundaries | Rejected | Becomes tangled; hard to swap LLM or queue adapters |
| **Modular monolith + worker** | **Chosen** | Simplest design that meets every requirement |
| Microservices (one per pipeline stage) | Rejected | No independent teams or scaling profile justifies it; adds ops burden and distributed failure modes |
| Event-driven with a streaming platform (Event Hubs/Kafka) | Rejected for now | Volumes are per-file batches, not continuous streams. A queue is enough |
| Serverless functions (Azure Functions per stage) | Rejected | 10-minute-plus jobs, large in-memory files and cold starts fit poorly; Container Apps gives a similar scale-to-zero |
| Domain-driven design | Applied lightly | One bounded context; DDD used for entities, aggregates and domain events, without strategic context mapping |

## 4. Key architectural decisions

| ADR | Decision |
|---|---|
| [ADR-001](adr/ADR-001.md) | Modular monolith instead of microservices |
| [ADR-002](adr/ADR-002.md) | The LLM proposes the mapping; deterministic code applies it |
| [ADR-003](adr/ADR-003.md) | PostgreSQL as the system of record |
| [ADR-004](adr/ADR-004.md) | Async jobs: Postgres queue (MVP), Service Bus (production) |
| [ADR-005](adr/ADR-005.md) | Azure Container Apps instead of AKS |
| [ADR-006](adr/ADR-006.md) | Entra ID OIDC, app-role RBAC, maker-checker |
| [ADR-007](adr/ADR-007.md) | Claude via Microsoft Foundry, masked samples only; data boundary to confirm |
| [ADR-008](adr/ADR-008.md) | Human approval is required before go-live |

## 5. Trade-offs accepted

- **One database** is a shared failure domain. This is mitigated with zone-redundant HA and point-in-time restore (PITR).
- **The LLM proposes once per format**, so a single bad proposal affects every row. This is mitigated by mandatory mapping review on first use, validation rules and an F1 evaluation gate.
- **Deterministic transforms** cannot handle truly free-text columns. Those are flagged for manual handling rather than sent to the LLM row by row.
- **Azure-specific services** (Foundry, Service Bus, Entra ID) create some lock-in. This is mitigated by the ports and adapters, and is acceptable because NT already runs on Azure [FACT].

## 6. Architectural risks (summary; full register in 14)

1. LLM mapping quality varies by custodian format.
2. The real target schema is unknown (Q-1).
3. Large XLSX files cause worker memory pressure.
4. Prompt injection via cell contents.
5. Model-risk approval for an external model family (Q-7).

# 07 — Component Architecture (C4 Level 3)

Scope: the Onboarding API and Pipeline Worker, which share one hexagonal codebase.

<!-- mermaid:component-diagram.mmd -->
```mermaid
%% C4 Level 3 - Components of the Onboarding API + Pipeline Worker (one codebase, hexagonal)
flowchart LR
    classDef comp fill:#85bbf0,stroke:#5d82a8,color:#000
    classDef port fill:#ffe6a7,stroke:#b38f2d,color:#000
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff

    spa["Review Web App"]:::ext

    subgraph inbound["Inbound adapters"]
        rest["REST Controllers<br/>/api/v1 - authn, RBAC, validation"]:::port
        consumer["Job Consumer<br/>queue listener, idempotent"]:::port
    end

    subgraph domain["Domain modules"]
        ingest["Ingestion<br/>checksum, type sniff, scan hook"]:::comp
        profiler["Schema Profiler<br/>column types, formats, stats"]:::comp
        agent["Mapping Agent<br/>LLM proposes mapping + rules"]:::comp
        registry["Mapping Registry<br/>versioned per custodian"]:::comp
        transform["Transform Engine<br/>deterministic apply"]:::comp
        validate["Validation Engine<br/>ISIN/CUSIP, dates, ccy, recon"]:::comp
        scorer["Confidence Scorer<br/>row flags + reasons"]:::comp
        review["Review Workflow<br/>state machine, maker-checker"]:::comp
        export["Export<br/>NT standard format"]:::comp
        audit["Audit Log<br/>append-only, hash-chained"]:::comp
        evalh["Evaluation Harness<br/>F1 vs golden dataset"]:::comp
    end

    subgraph outbound["Outbound adapters"]
        repo["Postgres Repositories"]:::port
        files["Blob Adapter"]:::port
        llmport["LLM Port<br/>Foundry / Anthropic client"]:::port
        qport["Queue Port<br/>PG queue / Service Bus"]:::port
        sink["Reporting Sink"]:::port
    end

    spa --> rest
    rest --> ingest
    rest --> review
    rest --> registry
    ingest --> qport
    consumer --> profiler
    profiler --> registry
    registry -- "no approved mapping" --> agent
    agent --> llmport
    registry -- "approved mapping" --> transform
    agent -- "proposal" --> review
    transform --> validate
    validate --> scorer
    scorer --> review
    review -- "approved" --> export
    export --> sink
    export --> files
    ingest --> files
    ingest --> audit
    agent --> audit
    review --> audit
    export --> audit
    evalh --> transform
    evalh --> validate
    registry --> repo
    review --> repo
    audit --> repo
    scorer --> repo
```
<!-- /mermaid -->

## Components

| Component | Responsibility | Key rules |
|---|---|---|
| **REST Controllers** (inbound adapter) | HTTP endpoints, JWT claims → user context, RBAC check, Pydantic validation | No business logic |
| **Job Consumer** (inbound adapter) | Reads queue messages; calls the pipeline step; acknowledges after commit | Idempotent: `(job_id, step)` unique |
| **Ingestion** | Accept file, SHA-256 checksum, detect type by content (not extension), size limit, malware-scan hook, store raw | Rejects duplicates by checksum within a case |
| **Schema Profiler** | Per column: inferred type, detected formats (for example `DD/MM/YYYY`), null %, cardinality, min/max, 20 sample values; header fingerprint | Streaming with Polars |
| **Mapping Agent** | Builds a masked prompt (headers + profile + masked samples + target schema); calls the LLM port; validates the JSON against the schema; one repair retry | Never sends whole files; treats cell text as data |
| **Mapping Registry** | Stores mappings, versioned, keyed by `(custodian, header_fingerprint)`; states `PROPOSED → APPROVED → RETIRED` | Approved mappings reused; LLM skipped |
| **Transform Engine** | Applies mapping rules: rename, cast, date parse, sign flip, code lookup tables, split/merge columns | Pure, deterministic, unit-tested; no LLM |
| **Validation Engine** | Pluggable rules: ISIN/CUSIP check digit, ISO 4217, ISO 8601, `trade_date ≤ settle_date`, `qty × price ≈ amount ± tolerance`, running cash balance reconciliation | Rule = one class |
| **Confidence Scorer** | Combines mapping confidence + validation results → row flag (`OK`, `WARN`, `ERROR`) + reasons | Thresholds configurable [OPEN Q-8] |
| **Review Workflow** | State machine for the case: `RECEIVED → PROFILED → MAPPING_PROPOSED → MAPPING_APPROVED → TRANSFORMED → IN_REVIEW → READY_FOR_APPROVAL → APPROVED → EXPORTED`, plus `NEEDS_MANUAL_MAPPING`, `REJECTED`, `FAILED` | Maker-checker on `APPROVED` |
| **Export** | Writes the standard-format file (CSV/Parquet) + manifest with row counts and checksums; sends it to the reporting sink | Idempotent by export id |
| **Audit Log** | Append-only events `{actor, action, entity, before, after, ts, prev_hash, hash}` in the same transaction as the change | No UPDATE/DELETE grants |
| **Evaluation Harness** | Runs the pipeline against the golden dataset; per-field precision, recall, F1; outputs a report; used as a CI gate | Golden set versioned in the repo |
| **Postgres Repositories / Blob Adapter / LLM Port / Queue Port / Reporting Sink** (outbound adapters) | Infrastructure access behind interfaces | MVP and production swap adapters only |

## Module dependency rules (enforced by import-linter)

- Inbound adapters → domain modules → outbound **ports** (interfaces). Never domain → concrete adapter.
- The Transform and Validation engines must not import the LLM port. This guarantees determinism.
- Audit is called by every state-changing module; Audit calls nothing except the repository.

## Domain model (core entities)

`OnboardingCase` (client, prior custodian, status) 1→N `SourceFile` 1→1 `Profile`; `SourceFile` N→1 `Mapping` (versioned); `SourceFile` 1→N `StagedRow` (normalized fields, flag, reasons); `StagedRow` 1→N `RowDecision`; `OnboardingCase` 1→N `Approval`; everything → `AuditEvent`.

**Domain events** (written to the audit/outbox table): `FileReceived`, `ProfileCompleted`, `MappingProposed`, `MappingApproved`, `TransformCompleted`, `RowCorrected`, `CaseApproved`, `ExportDelivered`, `JobFailed`.

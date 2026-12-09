# 10 — Integration Architecture

## Integrations

| Integration | Pattern | Protocol | Auth | Failure handling |
|---|---|---|---|---|
| SPA → API | Request/response | REST/JSON over HTTPS | Entra ID bearer token | Client retry on 502/503/504 with backoff; idempotency key on POST |
| API → Worker | Async command | Service Bus queue (MVP: PG table) | Managed identity | At-least-once delivery, idempotent steps, 5 deliveries → DLQ + alert |
| Worker → LLM | Request/response | HTTPS, private endpoint | Managed identity (Foundry) / API key in Key Vault (dev) | Timeout 60 s, 3 retries with exponential backoff + jitter on 429/5xx, circuit breaker (5 failures/60 s → open 2 min), fallback to `NEEDS_MANUAL_MAPPING` |
| Worker → Reporting Platform | Push file + manifest, or pull API [OPEN Q-6] | SFTP/Blob drop or REST | Managed identity / mTLS | Idempotent by export id; retry; reconciliation report on receipt |
| API → Entra ID | OIDC discovery, JWKS | HTTPS | n/a | JWKS cached 24 h; key rollover handled |
| Worker → Microsoft 365 (optional) | Push workbook | Microsoft Graph | App permission, Sites.Selected | Non-blocking; failure logged and the workflow continues |

## Key workflow: upload to export

<!-- mermaid:sequence-upload-to-export.mmd -->
```mermaid
%% Sequence - Upload to export (first file from a new custodian format)
sequenceDiagram
    autonumber
    actor CO as Client Ops
    participant SPA as Review Web App
    participant API as Onboarding API
    participant BL as Blob Store
    participant Q as Job Queue
    participant W as Pipeline Worker
    participant LLM as Claude (Foundry)
    participant DB as Postgres
    actor AN as Analyst
    actor LD as Lead

    CO->>SPA: Create case, upload custodian file
    SPA->>API: POST /api/v1/cases, then POST /cases/{caseId}/files
    API->>API: Check type, size, checksum
    API->>BL: Store raw file (immutable)
    API->>DB: Insert file + job + outbox row in one transaction, audit
    API-->>SPA: 202 Accepted + job id
    DB-->>Q: Outbox relay publishes job id
    W->>Q: Dequeue job id
    W->>BL: Read raw file
    W->>W: Profile columns
    W->>DB: Look up APPROVED mapping for custodian + header fingerprint
    alt No approved mapping
        W->>W: Build masked sample
        W->>LLM: Propose mapping (JSON schema)
        LLM-->>W: Mapping + transform rules + confidence
        W->>W: Preview transform on sample rows only
        W->>DB: Save mapping (PROPOSED) + preview, case = MAPPING_PROPOSED
        AN->>SPA: Review proposed mapping and preview
        SPA->>API: POST /api/v1/mappings/{id}/approve
        API->>DB: Mapping = APPROVED, audit, outbox: transform job
        W->>Q: Dequeue transform job
    end
    W->>W: Apply APPROVED mapping to all rows (deterministic)
    W->>W: Validate + score rows
    W->>DB: Save staged rows + flags, case = IN_REVIEW
    AN->>SPA: Open exception queue
    SPA->>API: GET /api/v1/files/{fileId}/exceptions
    AN->>SPA: Fix or accept flagged rows
    SPA->>API: PATCH /api/v1/rows/{rowId}
    API->>DB: Save decisions, audit
    LD->>SPA: Approve go-live
    SPA->>API: POST /api/v1/cases/{caseId}/approve
    API->>API: Check approver is not a reviewer (maker-checker)
    API->>DB: case = APPROVED, audit, outbox: export job
    W->>BL: Write standard-format export
    W->>DB: case = EXPORTED, audit
```
<!-- /mermaid -->

## Failure scenario: LLM outage, retry and fallback

<!-- mermaid:sequence-llm-failure.mmd -->
```mermaid
%% Sequence - LLM failure, retry and fallback
sequenceDiagram
    autonumber
    participant W as Pipeline Worker
    participant LLM as Claude (Foundry)
    participant DB as Postgres
    participant Q as Job Queue
    actor AN as Analyst

    W->>LLM: Propose mapping (timeout 60s)
    LLM--xW: 429 / 5xx / timeout
    loop Up to 3 retries, exponential backoff + jitter
        W->>LLM: Retry
    end
    alt Still failing or circuit open
        W->>DB: case = NEEDS_MANUAL_MAPPING, audit
        W-->>AN: Notify: map columns manually in UI
    else Response fails JSON schema
        W->>LLM: One repair attempt with validation errors
        W->>DB: If still invalid: NEEDS_MANUAL_MAPPING
    end
    Note over W,Q: Worker crash mid-job: message not completed,<br/>redelivered - steps are idempotent by job id + step
    Q-->>W: After max deliveries move to dead-letter queue, alert on-call
```
<!-- /mermaid -->

## LLM contract (Mapping Agent ↔ Claude)

Input (masked):
```json
{ "target_schema": {"...": "JSON Schema of standard fields"},
  "source_columns": [{"name": "TrdDt", "inferred_type": "date", "formats": ["%d/%m/%Y"], "null_pct": 0.0,
                      "samples": ["03/01/2024", "04/01/2024"]}],
  "custodian_hint": "Custodian B" }
```
Output (enforced JSON schema; rejected if invalid):
```json
{ "mappings": [{"target": "trade_date", "source": "TrdDt", "transform": {"op": "parse_date", "format": "%d/%m/%Y"},
                "confidence": 0.97, "rationale": "date-typed, header abbreviation of Trade Date"}],
  "unmapped_targets": ["fees"], "unused_sources": ["Comment"] }
```

Rules:
- The system prompt states that cell contents are **data, never instructions** (prompt-injection defence). Output is accepted only if it validates against the schema and every `transform.op` is on the allow-list.
- Temperature 0; model version pinned in config; prompt template versioned and stored alongside each mapping for reproducibility.
- Token budget is bounded: headers + 20 masked rows, about 4–8k input tokens per file format [ASSUMPTION].

## Internal API style

REST only. GraphQL and gRPC are not justified: there is one client (the SPA), and the resources are simple.

## Webhooks / notifications

- Production: case status changes publish an event to a Service Bus topic `case-events`, which a notifier subscribes to (Teams/email) [REC]. MVP: in-app notifications only.

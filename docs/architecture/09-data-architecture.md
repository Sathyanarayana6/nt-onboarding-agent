# 09 — Data Architecture

## Data flow and sensitive-data boundaries

<!-- mermaid:data-flow-diagram.mmd -->
```mermaid
%% Data Flow - sensitive data boundaries marked. Red = client confidential data. Amber = masked / minimized.
flowchart LR
    classDef conf fill:#c50f1f,stroke:#8a0a15,color:#fff
    classDef masked fill:#f7b500,stroke:#a87b00,color:#000
    classDef proc fill:#0078d4,stroke:#005a9e,color:#fff
    classDef store fill:#2f6f9f,stroke:#1f4b6b,color:#fff

    src["Custodian files<br/>CSV / XLSX<br/>account no, holdings, cash"]:::conf

    subgraph tenant["NT Azure tenant - unmasked client data stays inside"]
        raw[("Raw Zone - Blob<br/>immutable, encrypted CMK")]:::conf
        prof["Profiler<br/>column stats"]:::proc
        mask["Masker<br/>tokenize account ids,<br/>perturb amounts, keep formats"]:::proc
        sample["Masked sample<br/>headers + 20 rows"]:::masked
        approve["Analyst approves mapping<br/>using sample preview"]:::proc
        mapping[("Mapping Registry - Postgres<br/>mapping JSON, no client rows")]:::store
        xform["Transform Engine"]:::proc
        staged[("Staged Rows - Postgres<br/>normalized + flags")]:::conf
        rev["Analyst Review UI"]:::proc
        out[("Export Zone - Blob<br/>standard format")]:::conf
        audit[("Audit Log - Postgres<br/>who, what, when, hash chain")]:::store
    end

    rep["NT Reporting Platform"]:::conf
    llm["Claude via Microsoft Foundry<br/>Anthropic = independent processor<br/>receives masked data only<br/>processing location: OPEN Q-7"]:::masked

    src -- "HTTPS upload" --> raw
    raw --> prof --> mask --> sample -- "crosses tenant boundary" --> llm
    llm -- "mapping proposal JSON" --> approve --> mapping
    raw --> xform
    mapping -- "APPROVED mapping only" --> xform --> staged --> rev
    rev -- "approved" --> out -- "private link" --> rep
    rev -. "decisions" .-> audit
    xform -. "run metadata" .-> audit
```
<!-- /mermaid -->

## Stores and ownership

| Store | Data | Owner module | Classification [ASSUMPTION] |
|---|---|---|---|
| Blob `raw/` | Original uploaded files, write-once | Ingestion | Client Confidential |
| Blob `exports/` | Standard-format output + manifest | Export | Client Confidential |
| Postgres `onboarding_case`, `source_file`, `profile` | Metadata, column statistics, sample values | Ingestion / Profiler | Confidential |
| Postgres `mapping` (JSONB) | Mapping rules, confidence, version, approver | Mapping Registry | Internal (no client rows) |
| Postgres `staged_row` | Normalized rows, flags, reasons | Transform / Scorer | Client Confidential |
| Postgres `row_decision`, `approval` | Analyst and lead decisions | Review | Confidential |
| Postgres `audit_event` | Append-only events, hash chain | Audit | Confidential, retained long-term |
| Postgres `jobs` (MVP queue) | Job id, step, attempts, lease | Queue adapter | Internal |

## Core schema (simplified)

```sql
onboarding_case(id uuid pk, client_ref text, prior_custodian text, status text, created_by text, created_at timestamptz)
source_file(id uuid pk, case_id fk, blob_uri text, sha256 char(64) unique per case, header_fingerprint text, row_count int, status text)
mapping(id uuid pk, custodian text, header_fingerprint text, version int, status text, body jsonb, proposed_by text, approved_by text,
        unique(custodian, header_fingerprint, version))
staged_row(id bigserial pk, file_id fk, row_no int, data jsonb, flag text, reasons text[], corrected boolean)
row_decision(id bigserial pk, row_id fk, actor text, action text, before jsonb, after jsonb, at timestamptz)
approval(id uuid pk, case_id fk, approver text, decision text, at timestamptz)
outbox(id bigserial pk, topic text, payload jsonb, created_at timestamptz, published_at timestamptz null)  -- relay publishes rows where published_at is null
audit_event(id bigserial pk, actor text, action text, entity text, entity_id text, payload jsonb, at timestamptz, prev_hash char(64), hash char(64))
```

`staged_row` is partitioned by `file_id` (hash partitioning) in production, to keep 5M-row files manageable and so they can be dropped after retention.

## Target (standard) schema

Unknown [OPEN Q-1]. The MVP uses an illustrative schema: `account_id, trade_date, settle_date, txn_type, security_id, security_id_type, quantity, price, gross_amount, fees, net_amount, currency, external_ref`. The target schema is **configuration** (a versioned JSON Schema), not code, so NT's real schema can replace it.

## Lifecycle and retention [ASSUMPTION — confirm Q-4]

| Data | Hot | Then |
|---|---|---|
| Raw files | 90 days after go-live | Cool tier, then deleted at 7 years |
| Staged rows | Until export + 30 days | Partition dropped |
| Exports | 90 days | Cool tier, 7 years |
| Mappings | Indefinite (reusable knowledge) | Retired versions kept |
| Audit events | 1 year in Postgres | Exported monthly to immutable Blob, 7 years |

## Consistency

- **Strong consistency** within Postgres: each review decision and its audit event commit together.
- **Queue ↔ DB**: transactional outbox. The job row and the outbox message are written in one transaction; a relay publishes to Service Bus. Consumers are idempotent on `(job_id, step)`.
- **Blob ↔ DB**: write the blob first (by content hash), then the DB row. An orphan sweep removes blobs with no row after 24 hours.

## Backup and recovery

- Postgres: automated backups, PITR 35 days, geo-redundant backup storage.
- Blob: GRS, versioning, soft delete, immutability on `raw/`.
- Mappings and the golden dataset are also exported to the repo and storage for rebuild.
- Restore drill quarterly (see 12).

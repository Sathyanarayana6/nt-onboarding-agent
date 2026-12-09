# 02 — Requirements Analysis

## A. Business requirements

| ID | Requirement | Source |
|---|---|---|
| BR-1 | Cut historical-data preparation time per client substantially (target: at least 80%) | [FACT] NT reported 83% |
| BR-2 | Keep humans accountable: analysts validate before go-live | [FACT] |
| BR-3 | Client data must not leave the NT tenant or train external models | [FACT]. Met by masking: only masked samples reach the model (ADR-007) |
| BR-4 | Reuse prior work: a mapping approved once is reused for the same custodian format | [REC] |
| BR-5 | Every decision must be auditable (who, what, when, why) | [ASSUMPTION] standard for a regulated custodian |

**Business workflow:** Upload → Profile → Propose mapping → Transform → Validate → Score → Review exceptions → Approve mapping → Lead approves go-live → Export → Archive.

## B. Functional requirements

| ID | Feature | Notes |
|---|---|---|
| FR-1 | Upload CSV/XLSX files (one or many per onboarding case) | Max size: [ASSUMPTION] 500 MB per file |
| FR-2 | Profile columns: inferred type, format, null %, distinct count, sample values | |
| FR-3 | Propose a mapping from source columns to the target schema, plus transform rules (date format, sign flip, code lookup), each with a confidence score | LLM, structured JSON output |
| FR-4 | Reuse an approved mapping when the custodian and header fingerprint match | Skips the LLM |
| FR-5 | Apply the mapping deterministically to all rows | Pure functions, no LLM |
| FR-6 | Validate: ISIN/CUSIP check digits, ISO 4217 currency, ISO 8601 dates, trade date ≤ settle date, quantity × price ≈ amount, cash and position reconciliation against an opening balance if provided | |
| FR-7 | Flag rows with reasons; compute row and file confidence | |
| FR-8 | Review UI: mapping editor, exception grid, bulk accept, inline fix, comments | |
| FR-9 | Maker-checker: the lead who approves go-live cannot be the analyst who reviewed it | |
| FR-10 | Export in the NT standard format (CSV/Parquet) to the reporting sink | Target schema [OPEN] |
| FR-11 | Append-only audit log of every state change and decision | |
| FR-12 | Evaluation harness: precision, recall and F1 per field against a labelled golden dataset; run in CI | |
| FR-13 | Manual mapping fallback when the LLM is unavailable | Resilience |

**API (v1, REST, JSON):** `POST /cases`, `GET /cases/{caseId}`, `POST /cases/{caseId}/files` (returns a job id), `GET /jobs/{jobId}`, `GET /files/{fileId}/profile`, `GET|PUT /mappings/{id}`, `POST /mappings/{id}/approve`, `GET /files/{fileId}/exceptions`, `PATCH /rows/{rowId}`, `POST /cases/{caseId}/approve`, `GET /cases/{caseId}/export`, `GET /audit?caseId=`, `GET /mappings?custodian=`. A **case** is one client onboarding; it has many **files**; each file is processed by **jobs** (one per pipeline step).

## C. Non-functional requirements

All numbers are **[ASSUMPTION] targets to confirm**. No real NT workload figures are public.

| Quality | Target (MVP) | Target (Production) |
|---|---|---|
| Scalability | 1 user, files ≤ 100k rows | ~50 concurrent analysts; files up to 5M rows; ~100 onboarding cases per month |
| Availability | Best effort | 99.9% during business hours (it is an internal tool, not client-facing) |
| Performance | 100k rows processed < 2 min | 1M rows < 10 min; review grid page < 500 ms p95 |
| Accuracy | First-pass field-level F1 ≥ 0.95 on the golden set | Same, measured per custodian; regressions block release |
| Reliability | Jobs resumable | No lost jobs; at-least-once processing with idempotent steps |
| Security | Auth stub, no real data | Entra ID + MFA, private networking, CMK, least privilege |
| Maintainability | Modular boundaries, > 80% unit-test coverage of domain | Same |
| Extensibility | New validation rule = one class; new target field = config | Same |
| Interoperability | CSV/XLSX in, CSV/Parquet out | Plus SharePoint/Excel hand-off [OPEN] |
| Observability | Structured logs | OpenTelemetry traces, metrics, logs; SLO dashboards |
| Disaster recovery | n/a | RTO 4 h, RPO 15 min |
| Compliance | n/a | Audit retention 7 years [ASSUMPTION]; data residency per client contract [OPEN] |
| Cost | ≈ $0 local + LLM tokens | Scale-to-zero worker; LLM called once per new file format, not per row |

## D. Missing requirements and open questions

| ID | Question | Why it matters | Owner |
|---|---|---|---|
| Q-1 | What is NT's standard target schema? | Drives mapping, validation and export | NT reporting team [OPEN] |
| Q-2 | Real volumes: cases per month, rows per file, peak concurrency | Sizing, cost | Onboarding ops [OPEN] |
| Q-3 | Do source files contain direct PII (names, tax IDs)? | Masking rules, classification | Data privacy [OPEN] |
| Q-4 | Audit and data retention periods | Storage lifecycle | Compliance [OPEN] |
| Q-5 | Data residency (EU/APAC clients) | Single vs multi-region | Legal [OPEN] |
| Q-6 | Push export to the reporting platform, or let it pull? | Integration pattern | Reporting team [OPEN] |
| Q-7 | Is Claude in Foundry (Anthropic as independent processor, masked data only) approved by NT data-protection and model-risk governance? Which hosting option and data zone? | LLM choice, data boundary | Model risk, data privacy [OPEN] |
| Q-8 | Required F1 threshold per field for auto-acceptance | Review workload | Onboarding lead [OPEN] |

## E. Facts vs assumptions summary

- **[FACT]:** problem, results (83%, 96.5% F1), human-in-the-loop, Azure, data stays in-house. See 01.
- **[ASSUMPTION]:** every volume, latency, availability, retention and file-size number above.
- **[REC]:** reusing mappings, maker-checker, the LLM proposing instead of transforming, the evaluation gate in CI.

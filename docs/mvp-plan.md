# MVP Build Plan — Client Onboarding Agent

## Goal

Build a working demo of the architecture in `docs/architecture/` that runs locally and can be walked through in an interview in 5 minutes:

> Upload a messy file from a custodian → the AI proposes a column mapping → the analyst approves it → every row is transformed and validated → the analyst fixes the flagged rows → a lead approves → a clean file is exported. Show the F1 score and the audit trail.

**Time budget [ASSUMPTION]:** about 10 hours a week, so about **6 weeks**. That is the first half of the 12-week sprint. Weeks 7–12 are left for behavioural stories and mock interviews.

## In scope / out of scope

| In MVP | Left for later (production view only) |
|---|---|
| Docker Compose: `web`, `api`, `worker`, `postgres`, `azurite` | Azure deployment, Bicep, Front Door, APIM |
| Postgres queue (`SKIP LOCKED`) + outbox | Service Bus |
| Dev auth stub: pick a user and role in the UI, signed dev JWT | Entra ID |
| Claude via the Anthropic API (`claude-opus-5-5`, configurable), structured output | Foundry hosting |
| CSV + XLSX input (≤ 100k rows) | 5M-row files, Parquet conversion |
| 3 synthetic custodian formats + a golden labelled set | Real client data |
| Validation rules: ISIN check digit, ISO 4217, dates, trade ≤ settle, qty × price ≈ amount | Cash/position reconciliation against opening balances |
| Review UI: mapping editor, exception grid, approve | Comments, bulk actions by reason, M365 hand-off |
| Hash-chained audit log + audit view | Export to immutable Blob, Sentinel |
| F1 eval harness + CI gate (GitHub Actions) | Canary deploys, SLO alerts |

## Repo layout

```
nt-onboarding-agent/
  docker-compose.yml
  backend/                     Python 3.12, uv, FastAPI
    app/
      api/                     inbound adapter: routers, auth stub, schemas
      worker/                  inbound adapter: job loop + outbox relay
      domain/
        ingestion/ profiling/ mapping/ transform/ validation/
        scoring/ review/ export/ audit/
      ports/                   interfaces: llm, queue, blobs, repos
      adapters/                anthropic_llm, fake_llm, pg_queue, azurite_blob, pg_repos
      config/target_schema.json
    migrations/                Alembic
    tests/  unit/ integration/ fixtures/llm/   (recorded LLM responses)
    eval/   run_eval.py  golden/
  frontend/                    React + TypeScript + Vite + AG Grid
  data/synthetic/              generator script + generated custodian files
  docs/                        architecture (done) + this plan
  .github/workflows/ci.yml
```

## Milestones

Each milestone ends with something runnable and a commit.

### M0 — Skeleton (week 1, about 4 h)
- `git init`, README, `.gitignore`, `.env.example` (no real keys committed).
- Docker Compose with Postgres + Azurite; FastAPI `/health`; Vite app showing that health check.
- Alembic baseline; ruff, mypy and import-linter configured; CI runs lint and tests.
- **Done when:** `docker compose up` gives a page that says the API is healthy, and CI is green.

### M1 — Synthetic data and target schema (week 1, about 6 h)
- `target_schema.json`: the 13 standard fields (see doc 09).
- Generator for **3 custodians** with different quirks:
  - A: clean US-style, `MM/DD/YYYY`, ISIN.
  - B: European, `DD.MM.YYYY`, comma decimals, sells as negative quantities, German-ish headers.
  - C: XLSX, abbreviated headers (`TrdDt`, `Qty`, `Px`), CUSIP, combined `ccy/amt` column, a free-text `Comment` column.
- Planted errors: bad ISIN check digit, settle before trade, unknown currency, amount mismatch (about 3% of rows).
- **Golden set:** for each custodian, the correct mapping and the expected normalized output.
- **Done when:** `python data/synthetic/generate.py` writes the files and the golden set, with a fixed seed.

### M2 — Ingestion, profiling, queue (week 2, about 8 h)
- `POST /cases`, `POST /cases/{id}/files`: type sniffing, size limit, SHA-256, store in Azurite, file + job + outbox rows in one transaction.
- Worker loop: outbox relay → `jobs` table → `SKIP LOCKED` claim → idempotent `(job_id, step)`.
- Profiler with Polars: types, formats, null %, distinct count, 20 samples, header fingerprint.
- Audit log with a hash chain, written in the same transaction as each change.
- **Done when:** uploading the 3 files produces profiles in the DB, and an integration test proves a crashed job is retried exactly once in effect.

### M3 — Mapping agent (week 3, about 8 h) — the core
- Masker: tokenize ids, perturb amounts, mask free-text by default.
- Prompt + JSON schema for the proposal; allow-listed transform ops (`rename`, `cast`, `parse_date`, `negate`, `lookup`, `split`, `concat`, `default`).
- `AnthropicLLM` adapter (timeout, 3 retries, circuit breaker) and `FakeLLM` replaying recorded responses, so tests and CI never call the API.
- Mapping registry: reuse an `APPROVED` mapping when custodian + header fingerprint match.
- Fallback: on LLM failure or invalid output after one repair attempt, set `NEEDS_MANUAL_MAPPING`.
- **Done when:** for all 3 custodians the proposal is saved as `PROPOSED`, with a preview on the sample rows.

### M4 — Transform, validate, score (week 4, about 8 h)
- Deterministic transform engine (pure functions, unit-tested per op).
- Validation rules as one class each; a confidence scorer giving `OK`/`WARN`/`ERROR` + reasons.
- Bulk insert staged rows with `COPY`.
- **Eval harness:** per-field precision, recall and F1 against the golden set, and the share of planted errors caught. CI fails if F1 drops.
- **Done when:** `uv run python eval/run_eval.py` prints a per-custodian report. Target: field F1 ≥ 0.95 and ≥ 95% of planted errors flagged.

### M5 — Review UI and approvals (week 5, about 10 h)
- Dev auth stub: choose user + role (ClientOps, Analyst, Lead, Auditor); server-side RBAC on every route.
- Screens: cases list → upload → mapping review (source → target, confidence, sample preview, edit, approve) → exception grid (filter by flag and reason, inline fix, accept) → lead approval → audit timeline.
- Maker-checker enforced in the domain (lead cannot approve a case they reviewed).
- **Done when:** the full demo path works by clicking, and an API test proves maker-checker rejects self-approval.

### M6 — Export, polish, demo kit (week 6, about 8 h)
- Export standard-format CSV + manifest (row counts, checksum) to Azurite; download in the UI. Escape cells that start with formula characters.
- Second upload from the same custodian skips the LLM (mapping reused); show this in the UI.
- README with a 3-command quick start, architecture link, and a screenshot or GIF.
- Demo script (5 min) and a one-page "design trade-offs" note for the interview: LLM proposes vs transforms, F1, human in the loop, masking, why not microservices.
- **Done when:** a fresh clone → `docker compose up` → demo runs end to end, and the eval and CI pass.

## Testing approach

| Level | What |
|---|---|
| Unit | Each transform op, each validation rule, ISIN/CUSIP check digits, state machine, RBAC table |
| Integration | Testcontainers Postgres + Azurite; full pipeline with `FakeLLM` |
| Eval | Golden set F1 + error-catch rate; gate in CI |
| E2E | One Playwright test of the demo path (M6) |

## Risks for the MVP

| Risk | Plan |
|---|---|
| LLM proposals vary between runs | Temperature 0; record responses for tests; eval reports per run |
| Spending too long on the UI | AG Grid defaults; no custom design system; the UI is the last milestone |
| Docker on Windows is slow or unavailable | Postgres/Azurite in Docker, run API and worker natively with `uv run` if needed |
| API key leak | `.env` git-ignored, secret scanning in CI, a key only in a local env var |
| Scope creep | Anything in the right column of the scope table waits until after the interview |

## Needs from you

- An Anthropic API key in a local `.env` (needed from M3). Until then everything runs on `FakeLLM`.
- Docker Desktop running (the daemon did not respond when checked on 2026-12-08).
- A GitHub repo if you want CI and a public portfolio link (optional; it can stay local).

# nt-onboarding-agent

> Independent portfolio project. Not affiliated with, endorsed by or built with Northern Trust; all data is synthetic.

A portfolio project modelled on Northern Trust's AI client-onboarding agent (announced with Microsoft, November 2026). Clients joining from another custodian bring years of transaction history in that custodian's own format. This project profiles each file, has an LLM (Claude) **propose** a mapping to a standard schema from masked samples, an analyst approves it, and the mapping is then applied **deterministically** to every row. Rows are validated and scored, exceptions go to an analyst, a different person (a lead) approves go-live, and every step is written to an audit log.

![Case page after go-live: files exported with checksum, approvals and audit timeline](docs/img/case-exported.jpg)

- Architecture: [docs/architecture/README.md](docs/architecture/README.md)
- Build plan: [docs/mvp-plan.md](docs/mvp-plan.md)
- 5-minute demo: [docs/demo-script.md](docs/demo-script.md)
- Design trade-offs: [docs/design-tradeoffs.md](docs/design-tradeoffs.md)
- Azure demo deploy plan (not deployed): [docs/azure-deploy-plan.md](docs/azure-deploy-plan.md)

## Quick start (local)

Requires Docker Desktop and [uv](https://docs.astral.sh/uv/). Node 24 only for frontend work outside Docker.

```bash
cp .env.example .env                                            # fake LLM by default: no API key, no cost
docker compose up --build -d                                    # web http://localhost:5173, API http://localhost:8000/docs
cd backend && uv run python ../data/synthetic/generate.py       # synthetic custodian files in data/synthetic/out/
```

Then follow [the demo script](docs/demo-script.md): sign in with any name and a role, create a case, upload a file from `data/synthetic/out/`.

## What it does

1. **Intake:** upload CSV or Excel; stored with its SHA-256; profiled (types, formats, statistics).
2. **Mapping:** a new file layout gets a mapping proposal from Claude, built from masked samples only. A known layout reuses the approved mapping with no model call.
3. **Mapping approval:** an analyst reviews it with a preview, can edit it (saved as a new version), and someone other than the proposer approves.
4. **Transform and validate:** deterministic code transforms every row; rules check identifiers (CUSIP/ISIN check digits), ISO 4217 currency, dates, amounts that reconcile, duplicates. Each row is OK, WARN or ERROR with reasons.
5. **Exception review:** errors are fixed in a grid and re-validated; warnings are accepted with a note. Every decision is kept with before and after values.
6. **Go-live:** the analyst submits (only with nothing open); a lead who did not work on the case approves or sends it back with a comment. The case is frozen once submitted.
7. **Export:** a standard-format CSV plus a manifest (row count, SHA-256, source hash, mapping version, approvers), with spreadsheet formula injection escaped.
8. **Audit:** every step is an event in a hash-chained log, checked on the case page.

Develop without containers for the app itself:

```bash
docker compose up -d postgres azurite
cd backend && uv run alembic upgrade head && uv run onboarding-api
cd backend && uv run onboarding-worker
cd frontend && npm run dev
```

## Checks

```bash
cd backend && uv run ruff check . && uv run mypy && uv run lint-imports && uv run pytest
cd frontend && npm run lint && npm run build
```

## Evaluation

The eval harness runs the whole mapping, transform and validation path on the synthetic golden set and reports per-field precision, recall and F1, plus how many planted errors were flagged.

```bash
cd backend
uv run python ../data/synthetic/generate.py     # once: creates the files and the golden set
uv run python eval/run_eval.py                  # fake LLM: replays the golden mappings
uv run python eval/run_eval.py --llm anthropic  # real Claude call (set ONB_ANTHROPIC_API_KEY in .env)
uv run python eval/run_eval.py --check          # exits 1 below target; CI runs this
```

Targets: F1 at least 0.95 on every field (not just on average), at least 95% of planted errors flagged by the rule meant for them, and at most 2% of clean rows flagged ERROR. With the fake LLM the mapping is known to be correct, so that run measures the transform engine and the validation rules only (current result: F1 1.000, 36 of 36 planted errors caught, no false alarms). The `--llm anthropic` run is the one that measures the model.

### Real model results (claude-sonnet-5-5, 2026-12-08)

| Prompt | Runs | Result |
|---|---|---|
| map-v1 | 2 | 1 of 2 passed. In the failing run the model mapped currency with a lookup `{USX: USD}`, silently correcting a planted bad value, so 3 errors were missed. In the passing run it lowered confidence on currency, which then flagged every row WARN. |
| map-v2 | 3 | 3 of 3 passed: every field F1 1.000, 36 of 36 planted errors caught by the right rule in each run, no false alarms, no WARN rows. |

The fix was not only the prompt: `normalize` now rejects a lookup on any field without a fixed list of values, so a data-correcting mapping cannot be approved whatever the model returns. Three runs on three synthetic files is a small sample; real custodian files would need a larger golden set.

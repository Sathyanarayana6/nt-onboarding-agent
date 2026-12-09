# nt-onboarding-agent

A portfolio project modelled on Northern Trust's AI client-onboarding agent (announced with Microsoft, November 2026). Clients joining from another custodian bring years of transaction history in that custodian's own format. This project profiles each file, has an LLM (Claude) **propose** a mapping to a standard schema from masked samples, an analyst approves it, and the mapping is then applied **deterministically** to every row. Rows are validated and scored, exceptions go to an analyst, a different person (a lead) approves go-live, and every step is written to an audit log.

- Architecture: [docs/architecture/README.md](docs/architecture/README.md)
- Build plan: [docs/mvp-plan.md](docs/mvp-plan.md)

## Quick start (local)

Requires Docker Desktop, [uv](https://docs.astral.sh/uv/) and Node 24.

```bash
cp .env.example .env          # LLM runs in "fake" mode by default: no API key needed
docker compose up --build     # web on http://localhost:5173, API on http://localhost:8000
```

Develop without containers for the app itself:

```bash
docker compose up -d postgres azurite
cd backend && uv run alembic upgrade head && uv run onboarding-api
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

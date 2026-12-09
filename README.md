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

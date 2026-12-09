"""Integration fixtures: real Postgres (Testcontainers) + in-memory blob store.

Skipped automatically when Docker is not available.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from onboarding.adapters.blob import MemoryBlobStore

BACKEND = Path(__file__).resolve().parents[2]


def _docker_ok() -> bool:
    try:
        import docker

        docker.from_env(timeout=5).ping()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    if not _docker_ok():
        pytest.skip("Docker not available")
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as pg:
        url = pg.get_connection_url()
        os.environ["ONB_DATABASE_URL"] = url
        from onboarding.settings import get_settings

        get_settings.cache_clear()
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        command.upgrade(cfg, "head")
        yield url


@pytest.fixture
def engine(pg_url: str) -> Iterator[Engine]:
    eng = create_engine(pg_url)
    yield eng
    with eng.begin() as c:
        c.execute(
            text(
                "TRUNCATE export, job, outbox, audit_event, approval, row_decision, staged_row, "
                "profile, source_file, mapping, onboarding_case RESTART IDENTITY CASCADE"
            )
        )
    eng.dispose()


@pytest.fixture
def store() -> MemoryBlobStore:
    return MemoryBlobStore()


@pytest.fixture
def client(engine: Engine, store: MemoryBlobStore) -> Iterator[TestClient]:
    from onboarding.api import deps
    from onboarding.api.main import create_app

    app = create_app()

    def _db() -> Iterator[object]:
        with engine.begin() as conn:
            yield conn

    app.dependency_overrides[deps.db] = _db
    app.dependency_overrides[deps.blobs] = lambda: store
    with TestClient(app) as c:
        yield c


def token(client: TestClient, user: str, role: str) -> dict[str, str]:
    r = client.post("/api/v1/dev/token", json={"user": user, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from onboarding.adapters import queue_pg
from onboarding.adapters.blob import MemoryBlobStore
from onboarding.adapters.llm_fake import FakeLLM
from onboarding.services import pipeline
from onboarding.services.pipeline import PipelineDeps
from onboarding.worker.main import run_once

from .conftest import token

pytestmark = pytest.mark.integration
DATA = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "out"


def _new_case(client: TestClient, h: dict[str, str]) -> str:
    r = client.post(
        "/api/v1/cases", json={"client_ref": "PENSION-001", "prior_custodian": "Custodian A"},
        headers=h,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    return str(r.json()["case_id"])


def _upload(client: TestClient, h: dict[str, str], case_id: str, name: str) -> str:
    with (DATA / name).open("rb") as f:
        r = client.post(f"/api/v1/cases/{case_id}/files", files={"file": (name, f)}, headers=h)
    assert r.status_code == 202, r.text
    return str(r.json()["file_id"])


def test_upload_profile_and_audit(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    h = token(client, "olivia", "ClientOps")
    case_id = _new_case(client, h)
    file_id = _upload(client, h, case_id, "custodian_a_transactions.csv")

    # duplicate upload is rejected
    with (DATA / "custodian_a_transactions.csv").open("rb") as f:
        r = client.post(
            f"/api/v1/cases/{case_id}/files", files={"file": ("again.csv", f)}, headers=h
        )
    assert r.status_code == 409

    deps = PipelineDeps(blobs=store, raw_container="raw", llm=FakeLLM())
    assert run_once(engine, deps) is True  # profile
    assert run_once(engine, deps) is True  # map
    assert run_once(engine, deps) is False  # nothing left

    p = client.get(f"/api/v1/files/{file_id}/profile", headers=h).json()
    assert p["row_count"] == 400
    f = client.get(f"/api/v1/files/{file_id}", headers=h).json()
    assert f["status"] == "MAPPING_PROPOSED"
    assert {j["status"] for j in f["jobs"]} == {"DONE"}

    a = token(client, "aditi", "Auditor")
    audit = client.get(f"/api/v1/audit?case_id={case_id}", headers=a).json()
    actions = [e["action"] for e in audit["events"]]
    assert actions == ["CASE_CREATED", "FILE_RECEIVED", "PROFILE_COMPLETED", "MAPPING_PROPOSED"]
    assert audit["chain_broken_at"] is None


def test_rbac(client: TestClient) -> None:
    assert client.get("/api/v1/cases").status_code == 401
    auditor = token(client, "aditi", "Auditor")
    r = client.post(
        "/api/v1/cases", json={"client_ref": "x", "prior_custodian": "y"}, headers=auditor
    )
    assert r.status_code == 403
    ops = token(client, "olivia", "ClientOps")
    assert client.get("/api/v1/audit", headers=ops).status_code == 403


def test_rejects_non_tabular_upload(client: TestClient) -> None:
    h = token(client, "olivia", "ClientOps")
    case_id = _new_case(client, h)
    r = client.post(
        f"/api/v1/cases/{case_id}/files", files={"file": ("x.csv", b"\x00\x01binary")}, headers=h
    )
    assert r.status_code == 415


def test_failed_step_retries_then_dead_letters(
    client: TestClient, engine: Engine, store: MemoryBlobStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = token(client, "olivia", "ClientOps")
    case_id = _new_case(client, h)
    file_id = _upload(client, h, case_id, "custodian_b_umsaetze.csv")

    calls = {"n": 0}

    def boom(conn: object, deps: object, fid: str) -> None:
        calls["n"] += 1
        raise RuntimeError("simulated crash")

    monkeypatch.setitem(pipeline.STEPS, "profile", boom)
    deps = PipelineDeps(blobs=store, raw_container="raw", llm=FakeLLM())
    for _ in range(5):
        run_once(engine, deps)
        with engine.begin() as c:  # skip the backoff wait
            c.execute(text("UPDATE job SET run_after = now()"))
    with engine.begin() as c:
        st = queue_pg.job_status(c, file_id)[0]
    assert calls["n"] == 5
    assert st["status"] == "DEAD"
    assert "simulated crash" in st["last_error"]
    # failed attempts left no partial profile behind (step + completion are one transaction)
    with engine.begin() as c:
        assert c.execute(text("SELECT count(*) FROM profile")).scalar() == 0


def test_expired_lease_is_reclaimed(client: TestClient, engine: Engine) -> None:
    h = token(client, "olivia", "ClientOps")
    case_id = _new_case(client, h)
    _upload(client, h, case_id, "custodian_a_transactions.csv")
    with engine.begin() as c:
        queue_pg.relay_outbox(c)
        job = queue_pg.claim(c)
        assert job is not None
    with engine.begin() as c:  # worker "crashed": nothing else can claim while leased
        assert queue_pg.claim(c) is None
        c.execute(text("UPDATE job SET lease_until = now() - interval '1 second'"))
    with engine.begin() as c:
        again = queue_pg.claim(c)
    assert again is not None and again.id == job.id and again.attempts == 2


def _approve(engine: Engine, file_id: str) -> None:
    with engine.begin() as c:
        c.execute(text("UPDATE mapping SET status='APPROVED', approved_by='lena' WHERE id = "
                       "(SELECT mapping_id FROM source_file WHERE id = CAST(:f AS uuid))"),
                  {"f": file_id})  # fmt: skip


def test_mapping_reuse_and_llm_fallback(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    h = token(client, "olivia", "ClientOps")
    first = _upload(client, h, _new_case(client, h), "custodian_b_umsaetze.csv")
    deps = PipelineDeps(blobs=store, raw_container="raw", llm=FakeLLM())
    while run_once(engine, deps):
        pass
    m = client.get(f"/api/v1/files/{first}/mapping", headers=h).json()
    assert m["status"] == "PROPOSED" and m["preview"]["rows"][0]["errors"] == {}
    _approve(engine, first)

    # same layout, new client: approved mapping is reused, the LLM is not called
    spy = FakeLLM()
    second = _upload(client, h, _new_case(client, h), "custodian_b_umsaetze.csv")
    deps = PipelineDeps(blobs=store, raw_container="raw", llm=spy)
    while run_once(engine, deps):
        pass
    assert spy.calls == 0
    assert client.get(f"/api/v1/files/{second}", headers=h).json()["status"] == "MAPPING_APPROVED"

    # LLM down: file goes to manual mapping, job still completes
    down = PipelineDeps(blobs=store, raw_container="raw", llm=FakeLLM(fail_times=99))
    third = _upload(client, h, _new_case(client, h), "custodian_a_transactions.csv")
    while run_once(engine, down):
        pass
    f = client.get(f"/api/v1/files/{third}", headers=h).json()
    assert f["status"] == "NEEDS_MANUAL_MAPPING"
    assert {j["status"] for j in f["jobs"]} == {"DONE"}

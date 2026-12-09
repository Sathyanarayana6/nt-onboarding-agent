from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from onboarding.adapters.blob import MemoryBlobStore
from onboarding.adapters.llm_fake import FakeLLM
from onboarding.services.pipeline import PipelineDeps
from onboarding.worker.main import run_once

from .conftest import token
from .test_intake import DATA

pytestmark = pytest.mark.integration
API = "/api/v1"


def drain(engine: Engine, store: MemoryBlobStore, llm: FakeLLM | None = None) -> None:
    deps = PipelineDeps(blobs=store, raw_container="raw", llm=llm or FakeLLM())
    while run_once(engine, deps):
        pass


def setup_case(
    client: TestClient, engine: Engine, store: MemoryBlobStore, name: str
) -> tuple[str, str]:
    ops = token(client, "olivia", "ClientOps")
    case_id = client.post(f"{API}/cases", json={"client_ref": "P-9", "prior_custodian": "X"},
                          headers=ops).json()["case_id"]  # fmt: skip
    with (DATA / name).open("rb") as f:
        r = client.post(f"{API}/cases/{case_id}/files", files={"file": (name, f)}, headers=ops)
    file_id = r.json()["file_id"]
    drain(engine, store)
    return case_id, file_id


def rows(client: TestClient, file_id: str, h: dict[str, str], flag: str = "") -> list[Any]:
    q = f"?flag={flag}&limit=500" if flag else "?limit=500"
    return list(client.get(f"{API}/files/{file_id}/rows{q}", headers=h).json())


def test_full_review_flow_with_maker_checker(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    case_id, file_id = setup_case(client, engine, store, "custodian_a_transactions.csv")
    ana = token(client, "ana", "Analyst")
    ben = token(client, "ben", "Analyst")
    lead = token(client, "lee", "Lead")
    lead2 = token(client, "lou", "Lead")

    # Ana edits the proposed mapping (adds a rationale): it becomes a new version she proposed
    m = client.get(f"{API}/files/{file_id}/mapping", headers=ana).json()
    fields = {k: {**v, "rationale": "checked against the custodian's spec"}
              for k, v in m["body"].items()}  # fmt: skip
    r = client.put(f"{API}/files/{file_id}/mapping", json={"fields": fields}, headers=ana)
    assert r.status_code == 200, r.text
    new_id = r.json()["mapping_id"]
    m2 = client.get(f"{API}/files/{file_id}/mapping", headers=ana).json()
    assert m2["id"] == new_id and m2["version"] == m["version"] + 1
    assert m2["proposed_by"] == "ana" and m2["model"] == "human"

    # maker-checker: Ana cannot approve her own edit; Ben can
    r = client.post(f"{API}/mappings/{new_id}/approve", headers=ana)
    assert r.status_code == 403
    assert client.post(f"{API}/mappings/{new_id}/approve", headers=ben).status_code == 200
    drain(engine, store)

    errors = rows(client, file_id, ana, "ERROR")
    assert len(errors) == 12

    # ERROR rows cannot be accepted, and the case cannot be submitted yet
    r = client.post(f"{API}/rows/{errors[0]['id']}/accept", json={"note": "fine"}, headers=ana)
    assert r.status_code == 409
    r = client.post(f"{API}/cases/{case_id}/submit", headers=ana)
    assert r.status_code == 409 and "12 ERROR rows" in r.json()["detail"]

    # a wrong fix stays ERROR; a right fix clears it
    usx = next(e for e in errors if e["data"]["currency"] == "USX")
    r = client.post(f"{API}/rows/{usx['id']}/correct",
                    json={"changes": {"currency": "USZ"}}, headers=ana)  # fmt: skip
    assert r.json()["flag"] == "ERROR"
    for e in errors:
        changes = fix(e)
        r = client.post(
            f"{API}/rows/{e['id']}/correct",
            json={"changes": changes, "note": "per client statement"},
            headers=ana,
        )
        assert r.status_code == 200 and r.json()["flag"] == "OK", (e["reasons"], r.json())
    assert rows(client, file_id, ana, "ERROR") == []

    case = client.get(f"{API}/cases/{case_id}", headers=ana).json()
    assert case["files"][0]["rows"]["open_errors"] == 0

    # a lead cannot correct rows (RBAC), Ana submits
    r = client.post(f"{API}/rows/{usx['id']}/correct", json={"changes": {"fees": "1"}},
                    headers=lead)  # fmt: skip
    assert r.status_code == 403
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200

    # rows are frozen once submitted
    r = client.post(f"{API}/rows/{usx['id']}/correct", json={"changes": {"fees": "1"}},
                    headers=ana)  # fmt: skip
    assert r.status_code == 409

    # maker-checker on go-live: Ben approved the mapping, so he is a reviewer;
    # Lee rejects (comment required), Ana resubmits, Lou approves
    assert client.post(f"{API}/cases/{case_id}/decision", json={"decision": "REJECTED"},
                       headers=lead).status_code == 409  # fmt: skip
    r = client.post(
        f"{API}/cases/{case_id}/decision",
        json={"decision": "REJECTED", "comment": "recheck row 1"},
        headers=lead,
    )
    assert r.json()["status"] == "OPEN"
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200
    r = client.post(f"{API}/cases/{case_id}/decision", json={"decision": "APPROVED"},
                    headers=lead2)  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"

    audit = client.get(f"{API}/audit?case_id={case_id}", headers=lead).json()
    actions = [e["action"] for e in audit["events"]]
    for a in ["MAPPING_EDITED", "MAPPING_APPROVED", "TRANSFORM_COMPLETED", "ROW_CORRECTED",
              "CASE_SUBMITTED", "CASE_REJECTED", "CASE_APPROVED"]:  # fmt: skip
        assert a in actions, a
    assert audit["chain_broken_at"] is None


def test_lead_who_reviewed_cannot_approve_go_live(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    """The plan's done-when: an API test proving maker-checker rejects self-approval."""
    case_id, file_id = setup_case(client, engine, store, "custodian_b_umsaetze.csv")
    ana = token(client, "ana", "Analyst")
    lee = token(client, "lee", "Lead")
    mapping_id = client.get(f"{API}/files/{file_id}/mapping", headers=ana).json()["id"]
    # Lee (a lead) approves the mapping, so Lee has reviewed this case
    assert client.post(f"{API}/mappings/{mapping_id}/approve", headers=lee).status_code == 200
    drain(engine, store)
    for e in rows(client, file_id, ana, "ERROR"):
        r = client.post(f"{API}/rows/{e['id']}/correct", json={"changes": fix(e)}, headers=ana)
        assert r.json()["flag"] == "OK", r.json()
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200
    r = client.post(f"{API}/cases/{case_id}/decision", json={"decision": "APPROVED"},
                    headers=lee)  # fmt: skip
    assert r.status_code == 403 and "did not review" in r.json()["detail"]


def test_mapping_edit_rules(client: TestClient, engine: Engine, store: MemoryBlobStore) -> None:
    _, file_id = setup_case(client, engine, store, "custodian_c_txns.xlsx")
    ana = token(client, "ana", "Analyst")
    body = client.get(f"{API}/files/{file_id}/mapping", headers=ana).json()["body"]
    bad = {**body, "currency": {"source": "CcyAmt", "ops": [
        {"op": "lookup", "table": {"USX": "USD"}}]}}  # fmt: skip
    r = client.put(f"{API}/files/{file_id}/mapping", json={"fields": bad}, headers=ana)
    assert r.status_code == 422 and "lookup is only allowed" in r.json()["detail"]
    ops = token(client, "olivia", "ClientOps")
    r = client.put(f"{API}/files/{file_id}/mapping", json={"fields": body}, headers=ops)
    assert r.status_code == 403


def test_hand_mapping_after_llm_failure(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    ops = token(client, "olivia", "ClientOps")
    case_id = client.post(f"{API}/cases", json={"client_ref": "P-1", "prior_custodian": "A"},
                          headers=ops).json()["case_id"]  # fmt: skip
    name = "custodian_a_transactions.csv"
    with (DATA / name).open("rb") as f:
        file_id = client.post(f"{API}/cases/{case_id}/files", files={"file": (name, f)},
                              headers=ops).json()["file_id"]  # fmt: skip
    drain(engine, store, FakeLLM(fail_times=99))
    assert client.get(f"{API}/files/{file_id}", headers=ops).json()["status"] == (
        "NEEDS_MANUAL_MAPPING"
    )
    import json

    golden = json.loads((DATA / "golden" / "mappings.json").read_text(encoding="utf-8"))
    ana = token(client, "ana", "Analyst")
    r = client.put(f"{API}/files/{file_id}/mapping", json={"fields": golden["custodian_a"]},
                   headers=ana)  # fmt: skip
    assert r.status_code == 200, r.text
    f = client.get(f"{API}/files/{file_id}", headers=ops).json()
    assert f["status"] == "MAPPING_PROPOSED"


def fix(e: dict[str, Any]) -> dict[str, str]:
    """What an analyst would type after checking the client's statement."""
    d = e["data"]
    reasons = " ".join(e["reasons"])
    if "currency" in reasons:
        return {"currency": "USD" if d["currency"] == "USX" else d["currency"]}
    if "settlement" in reasons:
        trade = d["trade_date"]
        y, mth, day = (int(x) for x in trade.split("-"))
        import datetime as dt

        return {"settle_date": (dt.date(y, mth, day) + dt.timedelta(days=2)).isoformat()}
    if "security_id" in reasons:
        from onboarding.domain.validation.identifiers import (
            cusip_check_digit,
            isin_check_digit,
        )

        sid = d["security_id"]
        digit = isin_check_digit(sid[:11]) if d["security_id_type"] == "ISIN" else (
            cusip_check_digit(sid[:8]))  # fmt: skip
        return {"security_id": sid[:-1] + digit}
    if "amounts" in reasons:
        from decimal import Decimal

        gross = (Decimal(d["quantity"]) * Decimal(d["price"])).quantize(Decimal("0.01"))
        fees = Decimal(d["fees"])
        net = gross + fees if d["txn_type"] == "BUY" else gross - fees
        return {"gross_amount": str(gross), "net_amount": str(net)}
    raise AssertionError(reasons)


def _clear_errors(client: TestClient, file_id: str, h: dict[str, str]) -> None:
    for e in rows(client, file_id, h, "ERROR"):
        r = client.post(f"{API}/rows/{e['id']}/correct", json={"changes": fix(e)}, headers=h)
        assert r.json()["flag"] == "OK", r.json()


def _approve_mapping(client: TestClient, file_id: str, h: dict[str, str]) -> None:
    mid = client.get(f"{API}/files/{file_id}/mapping", headers=h).json()["id"]
    assert client.post(f"{API}/mappings/{mid}/approve", headers=h).status_code == 200


def test_submitted_and_approved_cases_are_frozen(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    case_id, file_id = setup_case(client, engine, store, "custodian_c_txns.xlsx")
    ops = token(client, "olivia", "ClientOps")
    ana = token(client, "ana", "Analyst")
    lou = token(client, "lou", "Lead")
    _approve_mapping(client, file_id, ana)
    drain(engine, store)
    _clear_errors(client, file_id, ana)
    body = client.get(f"{API}/files/{file_id}/mapping", headers=ana).json()["body"]
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200

    def frozen() -> None:
        name = "custodian_a_transactions.csv"
        with (DATA / name).open("rb") as f:
            r = client.post(f"{API}/cases/{case_id}/files", files={"file": (name, f)}, headers=ops)
        assert r.status_code == 409, r.text
        r = client.put(f"{API}/files/{file_id}/mapping", json={"fields": body}, headers=ana)
        assert r.status_code == 409, r.text

    frozen()
    assert client.post(f"{API}/cases/{case_id}/decision", json={"decision": "APPROVED"},
                       headers=lou).status_code == 200  # fmt: skip
    frozen()
    assert len(rows(client, file_id, ana)) == 400  # staged rows untouched


def test_approval_rechecks_readiness(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    """If a case changed after submission (here forced in the DB), go-live is refused."""
    case_id, file_id = setup_case(client, engine, store, "custodian_c_txns.xlsx")
    ana = token(client, "ana", "Analyst")
    _approve_mapping(client, file_id, ana)
    drain(engine, store)
    _clear_errors(client, file_id, ana)
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200
    with engine.begin() as c:
        c.execute(text("UPDATE staged_row SET flag='ERROR' WHERE row_no = 1 "
                       "AND file_id = CAST(:f AS uuid)"), {"f": file_id})  # fmt: skip
    r = client.post(f"{API}/cases/{case_id}/decision", json={"decision": "APPROVED"},
                    headers=token(client, "lou", "Lead"))  # fmt: skip
    assert r.status_code == 409 and "1 ERROR rows" in r.json()["detail"]


def test_warnings_must_be_accepted_before_submit(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    """A long settlement (20 days) is a WARN: it blocks submit until accepted with a note."""
    lines = (DATA / "custodian_a_transactions.csv").read_text(encoding="utf-8").splitlines()
    head, first = lines[0].split(","), lines[1].split(",")
    t, s = head.index("Trade Date"), head.index("Settlement Date")
    mm, dd, yyyy = first[t].split("/")
    late = dt.date(int(yyyy), int(mm), int(dd)) + dt.timedelta(days=20)
    first[s] = late.strftime("%m/%d/%Y")
    data = "\n".join([lines[0], ",".join(first), *lines[2:]]) + "\n"

    ops = token(client, "olivia", "ClientOps")
    ana = token(client, "ana", "Analyst")
    case_id = client.post(f"{API}/cases", json={"client_ref": "P-W", "prior_custodian": "A"},
                          headers=ops).json()["case_id"]  # fmt: skip
    r = client.post(f"{API}/cases/{case_id}/files",
                    files={"file": ("late.csv", data.encode())}, headers=ops)  # fmt: skip
    file_id = r.json()["file_id"]
    drain(engine, store)
    _approve_mapping(client, file_id, ana)
    drain(engine, store)
    _clear_errors(client, file_id, ana)

    (warn,) = rows(client, file_id, ana, "WARN")
    assert warn["row_no"] == 1 and warn["reasons"][0].startswith("settlement: settles 2")
    r = client.post(f"{API}/cases/{case_id}/submit", headers=ana)
    assert r.status_code == 409 and "1 WARN rows" in r.json()["detail"]
    r = client.post(f"{API}/rows/{warn['id']}/accept", json={"note": ""}, headers=ana)
    assert r.status_code == 422  # note is required
    r = client.post(f"{API}/rows/{warn['id']}/accept",
                    json={"note": "client confirmed delayed settlement"}, headers=ana)  # fmt: skip
    assert r.status_code == 200 and r.json()["decision"] == "ACCEPTED"
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200


def test_export_after_go_live_and_mapping_reuse(
    client: TestClient, engine: Engine, store: MemoryBlobStore
) -> None:
    case_id, file_id = setup_case(client, engine, store, "custodian_b_umsaetze.csv")
    ana = token(client, "ana", "Analyst")
    lou = token(client, "lou", "Lead")
    _approve_mapping(client, file_id, ana)
    drain(engine, store)
    _clear_errors(client, file_id, ana)
    # an analyst types a value that would run as a formula in Excel
    first = rows(client, file_id, ana)[0]
    r = client.post(
        f"{API}/rows/{first['id']}/correct",
        json={"changes": {"account_id": '=HYPERLINK("http://evil")'}},
        headers=ana,
    )
    assert r.json()["flag"] == "OK"
    assert client.get(f"{API}/files/{file_id}/export", headers=ana).status_code == 404
    assert client.post(f"{API}/cases/{case_id}/submit", headers=ana).status_code == 200
    assert client.post(f"{API}/cases/{case_id}/decision", json={"decision": "APPROVED"},
                       headers=lou).status_code == 200  # fmt: skip
    drain(engine, store)

    case = client.get(f"{API}/cases/{case_id}", headers=ana).json()
    assert case["status"] == "EXPORTED" and case["files"][0]["status"] == "EXPORTED"
    csv_r = client.get(f"{API}/files/{file_id}/export", headers=ana)
    assert csv_r.status_code == 200 and "attachment" in csv_r.headers["content-disposition"]
    man = client.get(f"{API}/files/{file_id}/export?part=manifest", headers=ana).json()
    assert man["row_count"] == 400
    assert man["sha256"] == hashlib.sha256(csv_r.content).hexdigest()
    assert man["sha256"] == case["files"][0]["export_sha256"]
    assert (
        man["review"]["approved_by"] == "lou" and man["review"]["corrected_rows"] == 13
    )  # 12 errors + the formula cell
    lines = csv_r.content.decode("utf-8").splitlines()
    assert lines[1].startswith("\"'=HYPERLINK(")  # quoted and escaped, inert in Excel
    actions = [e["action"] for e in client.get(f"{API}/audit?case_id={case_id}",
                                                 headers=lou).json()["events"]]  # fmt: skip
    assert actions[-5:] == ["CASE_APPROVED", "EXPORT_COMPLETED", "CASE_EXPORTED",
                            "EXPORT_DOWNLOADED", "EXPORT_DOWNLOADED"]  # fmt: skip

    # same custodian layout, new client: the approved mapping is reused (no LLM call)
    spy = FakeLLM()
    case2, file2 = setup_case(client, engine, store, "custodian_b_umsaetze.csv")
    drain(engine, store, spy)
    f2 = client.get(f"{API}/cases/{case2}", headers=ana).json()["files"][0]
    assert spy.calls == 0 and f2["mapping_reused"] is True and f2["status"] == "IN_REVIEW"

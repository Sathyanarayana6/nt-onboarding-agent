from pathlib import Path

import pytest

from onboarding.domain.audit.chain import GENESIS, event_hash, verify_chain
from onboarding.domain.ingestion.sniff import RejectedFile, sniff
from onboarding.domain.profiling.profiler import profile, read_table

DATA = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "out"
MB = 1024 * 1024


def _cols(p: dict) -> dict[str, dict]:  # type: ignore[type-arg]
    return {c["name"]: c for c in p["columns"]}


@pytest.fixture(scope="module", autouse=True)
def _need_data() -> None:
    if not (DATA / "custodian_a_transactions.csv").exists():
        pytest.skip("run data/synthetic/generate.py first")


def test_custodian_a_profile() -> None:
    raw = (DATA / "custodian_a_transactions.csv").read_bytes()
    r = sniff(raw, 100 * MB)
    assert r.kind == "csv"
    p = profile(read_table(raw, r.kind))
    c = _cols(p)
    assert p["row_count"] == 400
    assert c["Trade Date"]["inferred_type"] == "date"
    assert "%m/%d/%Y" in c["Trade Date"]["formats"]
    assert c["Quantity"]["inferred_type"] in ("integer", "decimal")
    assert c["Transaction Type"]["inferred_type"] == "code"
    assert len(c["ISIN"]["samples"]) == 20


def test_custodian_b_semicolon_and_decimal_comma() -> None:
    raw = (DATA / "custodian_b_umsaetze.csv").read_bytes()
    c = _cols(profile(read_table(raw, "csv")))
    assert c["Handelstag"]["formats"] == ["%d.%m.%Y"]
    assert c["Betrag"]["formats"] == ["decimal_sep=,"]
    assert c["Stueck"]["has_negative"] is True


def test_custodian_c_xlsx() -> None:
    raw = (DATA / "custodian_c_txns.xlsx").read_bytes()
    r = sniff(raw, 100 * MB)
    assert r.kind == "xlsx"
    c = _cols(profile(read_table(raw, "xlsx")))
    assert c["TrdDt"]["formats"] == ["%Y%m%d"]
    assert c["TrdDt"]["samples"][0].isdigit()  # no trailing ".0"
    assert c["CcyAmt"]["inferred_type"] == "currency_amount"


def test_sniff_rejects_binary_and_oversize() -> None:
    with pytest.raises(RejectedFile):
        sniff(b"\x00\x01\x02binary", MB)
    with pytest.raises(RejectedFile):
        sniff(b"a,b\n" * (MB // 2), MB)
    with pytest.raises(RejectedFile):
        sniff(b"PK\x03\x04not-really-a-zip", MB)


def test_audit_chain_detects_tampering() -> None:
    events = []
    prev = GENESIS
    for i in range(3):
        body = {"actor": "u", "action": f"a{i}", "entity": "case", "entity_id": "1", "payload": {}}
        h = event_hash(prev, body)
        events.append({"id": i + 1, **body, "prev_hash": prev, "hash": h})
        prev = h
    assert verify_chain(events) is None
    events[1]["action"] = "edited"
    assert verify_chain(events) == 2

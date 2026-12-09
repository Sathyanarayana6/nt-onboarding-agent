from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from onboarding.adapters.llm_fake import DEFAULT_RESPONSES, FakeLLM
from onboarding.domain.mapping.target import load_target
from onboarding.domain.scoring.scorer import low_confidence_fields, score
from onboarding.domain.staging import StagedRow, stage
from onboarding.domain.transform.engine import TransformedRow, transform_rows
from onboarding.domain.validation import rules

BACKEND = Path(__file__).resolve().parents[2]
OUT = BACKEND.parent / "data" / "synthetic" / "out"
needs_data = pytest.mark.skipif(not OUT.exists(), reason="run data/synthetic/generate.py first")

GOOD = {
    "account_id": "A-1", "trade_date": "2024-01-02", "settle_date": "2024-01-04",
    "txn_type": "BUY", "security_id": "US0378331005", "security_id_type": "ISIN",
    "quantity": "10", "price": "2.50", "gross_amount": "25.00", "fees": "1.00",
    "net_amount": "26.00", "currency": "USD", "external_ref": "R1",
}  # fmt: skip


def row(**changes: str | None) -> TransformedRow:
    return TransformedRow(row_no=1, data={**GOOD, **changes})


def names(fs: list[rules.Finding]) -> list[str]:
    return [f.rule for f in fs]


# ---------- transform engine ----------


def test_engine_keeps_going_after_a_bad_cell() -> None:
    body = {
        "trade_date": {"source": "d", "ops": [{"op": "parse_date", "format": "%d.%m.%Y"}]},
        "quantity": {"source": "q",
                     "ops": [{"op": "to_decimal", "decimal_sep": ","}, {"op": "abs"}]},
        "security_id_type": {"source": None, "ops": [{"op": "constant", "value": "ISIN"}]},
    }  # fmt: skip
    out = transform_rows(
        body, [{"d": "31.12.2024", "q": "-1.234,50"}, {"d": "2024-12-31", "q": "x"}]
    )
    assert out[0].data == {"trade_date": "2024-12-31", "quantity": "1234.50",
                           "security_id_type": "ISIN"}  # fmt: skip
    assert out[0].op_errors == {}
    assert out[1].data["trade_date"] is None and out[1].data["quantity"] is None
    assert set(out[1].op_errors) == {"trade_date", "quantity"}
    assert out[1].row_no == 2


# ---------- validation rules ----------


def test_clean_row_has_no_findings() -> None:
    assert rules.validate([row()], load_target()) == [[]]


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"security_id": "US0378331006"}, "security_id"),
        ({"security_id": "037833100", "security_id_type": "CUSIP"}, None),
        ({"security_id": "037833109", "security_id_type": "CUSIP"}, "security_id"),
        ({"currency": "USX"}, "currency"),
        ({"settle_date": "2023-12-30"}, "settlement"),
        ({"gross_amount": "26.75", "net_amount": "27.75"}, "amounts"),
        ({"net_amount": "24.00"}, "amounts"),
        ({"quantity": "-10", "gross_amount": "-25.00", "net_amount": "-24.00"}, "sign"),
        ({"trade_date": "02/01/2024"}, "type"),
        ({"txn_type": "TRANSFER"}, "type"),
        ({"account_id": None}, "required"),
    ],
)
def test_each_rule_flags_its_error(changes: dict[str, str | None], rule: str | None) -> None:
    found = names(rules.validate([row(**changes)], load_target())[0])
    assert set(found) == ({rule} if rule else set())


def test_sell_and_dividend_net_amounts() -> None:
    sell = row(txn_type="SELL", net_amount="24.00", external_ref="S1")
    div = row(txn_type="DIV", quantity="0", price="0", gross_amount="5.00", fees="0",
              net_amount="5.00")  # fmt: skip
    assert rules.validate([sell, div], load_target()) == [[], []]


def test_long_settlement_is_a_warning() -> None:
    (f,) = rules.SettlementDate().check(row(settle_date="2024-01-20"))
    assert f.severity == "WARN"


def test_transform_errors_are_reported_once() -> None:
    r = row(trade_date=None)
    r.op_errors["trade_date"] = "date '13/45/2024' does not match %m/%d/%Y"
    assert names(rules.validate([r], load_target())[0]) == ["transform"]


def test_duplicate_reference_flags_second_row_only() -> None:
    rows = [TransformedRow(i, {**GOOD, "external_ref": ref}) for i, ref in [(1, "X"), (2, "Y"),
                                                                            (3, "X")]]  # fmt: skip
    out = rules.DuplicateReference().check_file(rows)
    assert list(out) == [3] and "repeats row 1" in out[3][0].message


# ---------- scorer ----------


def test_scorer_flag_precedence_and_reasons() -> None:
    err = rules.Finding("currency", "ERROR", "'USX' is not an ISO 4217 code", "currency")
    warn = rules.Finding("settlement", "WARN", "settles 12 days after trade")
    assert score([]).flag == "OK"
    assert score([warn]).flag == "WARN"
    s = score([warn, err])
    assert s.flag == "ERROR" and s.reasons[1] == "currency: 'USX' is not an ISO 4217 code"


def test_low_confidence_fields() -> None:
    body = {"a": {"confidence": 0.95}, "b": {"confidence": 0.4}, "c": {}}
    assert low_confidence_fields(body) == ["b"]


def test_low_mapping_confidence_does_not_flag_rows() -> None:
    """Confidence is settled once at mapping approval, not stamped on every row."""
    body = {f["name"]: {"source": f["name"], "ops": [], "confidence": 0.95}
            for f in load_target()["fields"]}  # fmt: skip
    body["price"]["confidence"] = 0.5
    (staged,) = stage(body, [dict(GOOD)], load_target())
    assert staged.flag == "OK" and staged.reasons == []


# ---------- eval harness ----------


def _load_eval() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_eval", BACKEND / "eval" / "run_eval.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


@needs_data
def test_eval_passes_on_golden_mappings() -> None:
    ev = _load_eval()
    for c in ev.FILES:
        r = ev.evaluate(c, FakeLLM(), OUT)
        assert r.passed(), c
        assert r.caught == r.planted and not r.false_alarms


@needs_data
def test_eval_catches_a_wrong_mapping() -> None:
    """Swap trade and settle date columns: F1 must drop below target and --check must fail."""
    ev = _load_eval()
    replies: dict[str, Any] = json.loads(DEFAULT_RESPONSES.read_text(encoding="utf-8"))
    for reply in replies.values():
        by = {f["target"]: f for f in reply["fields"]}
        by["trade_date"]["source"], by["settle_date"]["source"] = (
            by["settle_date"]["source"], by["trade_date"]["source"],
        )  # fmt: skip
    r = ev.evaluate("custodian_a", FakeLLM(responses=replies), OUT)
    assert r.fields["trade_date"].f1 < 0.1 and r.micro_f1 < ev.TARGET_F1
    assert not r.passed()
    assert r.flags["ERROR"] > 300  # settle-before-trade fires on nearly every row


@needs_data
def test_eval_fails_when_one_field_is_partly_wrong() -> None:
    """A lookup that sends SELL to BUY breaks about a third of one field: still a failure."""
    ev = _load_eval()
    replies: dict[str, Any] = json.loads(DEFAULT_RESPONSES.read_text(encoding="utf-8"))
    for reply in replies.values():
        for f in reply["fields"]:
            if f["target"] == "txn_type":
                for pair in f["ops"][0]["table"]:
                    if pair["to"] == "SELL":
                        pair["to"] = "BUY"
    r = ev.evaluate("custodian_a", FakeLLM(responses=replies), OUT)
    assert r.micro_f1 >= ev.TARGET_F1  # the average alone would have passed
    assert r.fields["txn_type"].f1 < ev.TARGET_F1 and not r.passed()


@needs_data
def test_errors_flagged_for_the_wrong_reason_are_not_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rows still flagged ERROR, but not by the currency rule: they must not count as caught."""
    ev = _load_eval()
    real_stage = ev.stage

    def relabel(*args: Any) -> list[StagedRow]:
        return [
            replace(r, reasons=["type: relabelled"]) if any(
                x.startswith("currency: ") for x in r.reasons) else r
            for r in real_stage(*args)
        ]  # fmt: skip

    monkeypatch.setattr(ev, "stage", relabel)
    r = ev.evaluate("custodian_a", FakeLLM(), OUT)
    assert r.flags["ERROR"] == 12  # every planted row is still flagged ...
    assert r.caught == 9  # ... but the 3 currency rows were flagged by the wrong rule

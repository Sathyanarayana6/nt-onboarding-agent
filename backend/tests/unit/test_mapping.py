from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from onboarding.adapters.circuit import CircuitBreaker
from onboarding.adapters.llm_anthropic import AnthropicLLM
from onboarding.adapters.llm_fake import FakeLLM
from onboarding.domain.mapping import masking, prompt
from onboarding.domain.mapping.spec import MappingInvalid, llm_output_schema, normalize, preview
from onboarding.domain.mapping.target import load_target
from onboarding.domain.profiling.profiler import profile, read_table
from onboarding.domain.transform.ops import OpError, apply_ops
from onboarding.ports.llm import LLMError

OUT = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "out"
FILES = {
    "custodian_a": ("custodian_a_transactions.csv", "csv"),
    "custodian_b": ("custodian_b_umsaetze.csv", "csv"),
    "custodian_c": ("custodian_c_txns.xlsx", "xlsx"),
}
needs_data = pytest.mark.skipif(not OUT.exists(), reason="run data/synthetic/generate.py first")


def test_ops() -> None:
    assert apply_ops("13.09.2024", [{"op": "parse_date", "format": "%d.%m.%Y"}]) == "2024-09-13"
    ops = [{"op": "to_decimal", "decimal_sep": ","}, {"op": "abs"}]
    assert apply_ops("-1.234,50", ops) == Decimal("1234.50")
    assert apply_ops("1,234.50", [{"op": "to_decimal"}]) == Decimal("1234.50")
    split = [{"op": "split", "sep": " ", "index": 1}, {"op": "to_decimal"}]
    assert apply_ops("USD 99.5", split) == Decimal("99.5")
    assert apply_ops(None, [{"op": "constant", "value": "ISIN"}]) == "ISIN"
    with pytest.raises(OpError):
        apply_ops("KAUF", [{"op": "lookup", "table": {"VERKAUF": "SELL"}}])
    with pytest.raises(OpError):
        apply_ops("2024-13-45", [{"op": "parse_date", "format": "%Y-%m-%d"}])


def test_schema_is_structured_output_safe() -> None:
    s = json.dumps(llm_output_schema(load_target()))
    for banned in ("minimum", "maximum", '"additionalProperties": true'):
        assert banned not in s


def _profile(custodian: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    name, kind = FILES[custodian]
    df = read_table((OUT / name).read_bytes(), kind)  # type: ignore[arg-type]
    return profile(df), df.head(5).to_dicts()


@needs_data
def test_masking_hides_data_and_injection() -> None:
    p, _ = _profile("custodian_c")
    m = masking.mask_profile(p)
    text = json.dumps(m)
    raw_samples = [s for c in p["columns"] if c["inferred_type"] not in ("date", "code")
                   for s in c["samples"][:8] if s]  # fmt: skip
    leaked = [s for s in raw_samples if len(s) > 3 and s in text]
    assert leaked == []
    assert "ignore" not in text.lower()  # the planted injection comment is masked away
    assert m["header_fingerprint"] in prompt.build(m, load_target())["user"]


@needs_data
@pytest.mark.parametrize("custodian", list(FILES))
def test_fake_reply_round_trip_matches_golden(custodian: str) -> None:
    p, rows = _profile(custodian)
    target = load_target()
    reply = FakeLLM().propose_mapping(
        prompt.build(masking.mask_profile(p), target), llm_output_schema(target)
    )
    body, warnings = normalize(reply, p, target)
    assert warnings == []
    golden = json.loads((OUT / "golden" / "mappings.json").read_text(encoding="utf-8"))
    for name, spec in golden[custodian].items():
        assert body[name]["source"] == spec["source"]
    pv = preview(body, rows)
    with (OUT / "golden" / f"{custodian}_expected.csv").open(encoding="utf-8") as f:
        expected = list(csv.DictReader(f))[:5]
    for got, exp in zip(pv, expected, strict=True):
        assert got["errors"] == {}
        for k, v in exp.items():
            g = got["output"][k]
            if k in ("quantity", "price", "gross_amount", "fees", "net_amount"):
                assert Decimal(g) == Decimal(v), (k, g, v)
            else:
                assert g == v, (k, g, v)


def test_normalize_rejects_bad_proposals() -> None:
    target = load_target()
    p = {"columns": [{"name": "Konto"}]}
    with pytest.raises(MappingInvalid, match="not in the file"):
        normalize({"fields": [{"target": "account_id", "source": "Nope", "ops": [],
                               "confidence": 1}]}, p, target)  # fmt: skip
    with pytest.raises(MappingInvalid, match="not allowed"):
        normalize({"fields": [{"target": "account_id", "source": "Konto",
                               "ops": [{"op": "eval", "code": "x"}], "confidence": 1}]},
                  p, target)  # fmt: skip
    bad_lookup = {"op": "lookup", "table": [{"from": "K", "to": "PURCHASE"}]}
    with pytest.raises(MappingInvalid, match="outside"):
        normalize({"fields": [{"target": "txn_type", "source": "Konto", "ops": [bad_lookup],
                               "confidence": 1}]}, p, target)  # fmt: skip
    with pytest.raises(MappingInvalid, match="required"):
        normalize({"fields": []}, p, target)


def test_circuit_breaker_opens_and_half_opens() -> None:
    now = [0.0]
    b = CircuitBreaker(threshold=2, cooldown_s=10, clock=lambda: now[0])
    b.failure()
    b.check()
    b.failure()
    with pytest.raises(Exception, match="open"):
        b.check()
    now[0] = 11
    b.check()  # half-open lets one call through


def _client(reply: Any) -> Any:
    def create(**kw: Any) -> Any:
        assert "tool_choice" not in kw
        assert kw["output_config"]["format"]["type"] == "json_schema"
        return reply

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


def test_anthropic_adapter_parses_and_handles_refusal() -> None:
    ok = SimpleNamespace(stop_reason="end_turn",
                         content=[SimpleNamespace(type="text", text='{"fields": []}')])  # fmt: skip
    llm = AnthropicLLM(model="claude-opus-5-5", client=_client(ok))
    assert llm.propose_mapping({"system": "s", "user": "u"}, {}) == {"fields": []}
    refused = SimpleNamespace(stop_reason="refusal", content=[])
    llm = AnthropicLLM(model="claude-opus-5-5", client=_client(refused),
                       breaker=CircuitBreaker(threshold=1))  # fmt: skip
    with pytest.raises(LLMError, match="refusal"):
        llm.propose_mapping({"system": "s", "user": "u"}, {})
    with pytest.raises(LLMError, match="circuit open"):
        llm.propose_mapping({"system": "s", "user": "u"}, {})


def test_lookup_that_corrects_data_is_rejected() -> None:
    """Regression from a real Claude run: it mapped currency with a lookup USX -> USD.

    That would hide the bad value from validation, and the approved mapping would keep
    rewriting it in every later file with the same layout. Lookups are only for code fields.
    """
    p, _ = _profile("custodian_a")
    target = load_target()
    reply = FakeLLM().propose_mapping(
        prompt.build(masking.mask_profile(p), target), llm_output_schema(target)
    )
    for f in reply["fields"]:
        if f["target"] == "currency":
            f["ops"] = [{"op": "lookup", "table": [{"from": "USD", "to": "USD"},
                                                   {"from": "USX", "to": "USD"}]}]  # fmt: skip
    with pytest.raises(MappingInvalid, match="lookup is only allowed"):
        normalize(reply, p, target)


def test_prompt_forbids_correcting_values() -> None:
    assert prompt.PROMPT_VERSION == "map-v2"
    assert "Never correct, replace or guess data" in prompt.SYSTEM

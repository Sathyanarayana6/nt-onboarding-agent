"""Evaluation harness: run the full mapping + transform + validation path on the golden set.

For each synthetic custodian file it:
  1. profiles the file, masks the profile and asks the LLM for a mapping (as the worker does),
  2. validates the proposal and applies it to every row with the deterministic engine,
  3. compares every output cell with the golden expected file (per-field precision, recall, F1),
  4. checks that each planted error row was flagged ERROR, and counts false alarms.

Run from backend/:
  uv run python eval/run_eval.py                    # FakeLLM: replays the golden mappings
  uv run python eval/run_eval.py --llm anthropic    # real Claude call (needs ONB_ANTHROPIC_API_KEY)
  uv run python eval/run_eval.py --check            # exit 1 if below target (used in CI)

With the fake LLM the mapping is known to be right, so the score measures the transform engine
and the validation rules. With --llm anthropic it also measures the model's mapping quality.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from onboarding.adapters.llm_anthropic import AnthropicLLM
from onboarding.adapters.llm_fake import FakeLLM
from onboarding.domain.mapping import masking, prompt
from onboarding.domain.mapping.spec import MappingInvalid, llm_output_schema, normalize
from onboarding.domain.mapping.target import load_target
from onboarding.domain.profiling.profiler import profile, read_table
from onboarding.domain.staging import StagedRow, counts, stage
from onboarding.ports.llm import LLMError, LLMPort
from onboarding.settings import get_settings

DATA = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "out"
FILES = {
    "custodian_a": ("custodian_a_transactions.csv", "csv"),
    "custodian_b": ("custodian_b_umsaetze.csv", "csv"),
    "custodian_c": ("custodian_c_txns.xlsx", "xlsx"),
}
TARGET_F1 = 0.95  # every field, not the average: one badly mapped field must fail the gate
TARGET_ERROR_RECALL = 0.95
MAX_FALSE_ALARM_RATE = 0.02  # clean rows flagged ERROR, as a share of clean rows
# A planted error counts as caught only when the rule meant for it fired.
EXPECTED_RULE = {
    "bad_check_digit": "security_id",
    "settle_before_trade": "settlement",
    "unknown_currency": "currency",
    "amount_mismatch": "amounts",
}


@dataclass
class FieldScore:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


@dataclass
class Report:
    custodian: str
    mapping_ok: bool
    mapping_error: str = ""
    fields: dict[str, FieldScore] = field(default_factory=dict)
    flags: dict[str, int] = field(default_factory=dict)
    rows: int = 0
    planted: int = 0
    caught: int = 0
    missed: list[str] = field(default_factory=list)
    false_alarms: list[str] = field(default_factory=list)

    @property
    def micro_f1(self) -> float:
        total = FieldScore(
            sum(s.tp for s in self.fields.values()),
            sum(s.fp for s in self.fields.values()),
            sum(s.fn for s in self.fields.values()),
        )
        return total.f1 if self.mapping_ok else 0.0

    @property
    def error_recall(self) -> float:
        return self.caught / self.planted if self.planted else 1.0

    @property
    def min_f1(self) -> float:
        return min((s.f1 for s in self.fields.values()), default=0.0) if self.mapping_ok else 0.0

    @property
    def false_alarm_rate(self) -> float:
        clean = self.rows - self.planted
        return len(self.false_alarms) / clean if clean else 0.0

    def passed(self) -> bool:
        return (
            self.min_f1 >= TARGET_F1
            and self.error_recall >= TARGET_ERROR_RECALL
            and self.false_alarm_rate <= MAX_FALSE_ALARM_RATE
        )


def same(a: str | None, b: str | None, kind: str) -> bool:
    if a is None or b is None:
        return a == b
    if kind == "decimal":
        try:
            return Decimal(a) == Decimal(b)
        except InvalidOperation:
            return False
    return a == b


def score_fields(
    got: list[StagedRow], expected: list[dict[str, str]], target: dict[str, Any]
) -> dict[str, FieldScore]:
    scores = {f["name"]: FieldScore() for f in target["fields"]}
    kinds = {f["name"]: f["type"] for f in target["fields"]}
    for g, e in zip(got, expected, strict=True):
        for name, s in scores.items():
            pred, gold = g.data.get(name), e.get(name) or None
            if pred is not None and same(pred, gold, kinds[name]):
                s.tp += 1
            else:
                if pred is not None:
                    s.fp += 1
                if gold is not None:
                    s.fn += 1
    return scores


def evaluate(custodian: str, llm: LLMPort, data: Path) -> Report:
    fname, kind = FILES[custodian]
    target = load_target()
    df = read_table((data / fname).read_bytes(), kind)  # type: ignore[arg-type]
    prof = profile(df)
    try:
        reply = llm.propose_mapping(
            prompt.build(masking.mask_profile(prof), target), llm_output_schema(target)
        )
        body, _ = normalize(reply, prof, target)
    except (LLMError, MappingInvalid) as e:
        return Report(custodian, mapping_ok=False, mapping_error=f"{type(e).__name__}: {e}")

    rows = stage(body, df.to_dicts(), target)
    with (data / "golden" / f"{custodian}_expected.csv").open(encoding="utf-8") as f:
        expected = list(csv.DictReader(f))
    planted = {
        e["external_ref"]: e["error_type"]
        for e in json.loads((data / "golden" / "errors.json").read_text(encoding="utf-8"))[
            custodian
        ]
    }
    r = Report(custodian, mapping_ok=True, fields=score_fields(rows, expected, target))
    r.flags = counts(rows)
    r.rows = len(rows)
    r.planted = len(planted)
    for row, exp in zip(rows, expected, strict=True):
        ref = exp["external_ref"]
        if ref in planted:
            rule = EXPECTED_RULE[planted[ref]]
            if row.flag == "ERROR" and any(x.startswith(f"{rule}: ") for x in row.reasons):
                r.caught += 1
            else:
                r.missed.append(f"{ref} ({planted[ref]})")
        elif row.flag == "ERROR":
            r.false_alarms.append(f"{ref}: {'; '.join(row.reasons)}")
    return r


def build_llm(name: str) -> LLMPort:
    if name == "anthropic":
        s = get_settings()
        if not s.anthropic_api_key:
            sys.exit("Set ONB_ANTHROPIC_API_KEY in .env to run the eval against Claude.")
        return AnthropicLLM(model=s.anthropic_model, api_key=s.anthropic_api_key)
    return FakeLLM()


def print_report(reports: list[Report], llm: LLMPort) -> None:
    print(f"Eval on golden set  (llm: {llm.model})")
    print(
        f"Targets: every field F1 >= {TARGET_F1:.2f}, planted errors caught by the right rule "
        f">= {TARGET_ERROR_RECALL:.0%}, false alarms <= {MAX_FALSE_ALARM_RATE:.0%} of clean rows"
    )
    for r in reports:
        print(f"\n== {r.custodian} ==")
        if not r.mapping_ok:
            print(f"  mapping FAILED: {r.mapping_error}")
            continue
        print(f"  {'field':<18}{'precision':>10}{'recall':>8}{'F1':>7}")
        for name, s in r.fields.items():
            print(f"  {name:<18}{s.precision:>10.3f}{s.recall:>8.3f}{s.f1:>7.3f}")
        print(f"  lowest field F1   {r.min_f1:.3f}   (micro F1 {r.micro_f1:.3f})")
        print(f"  flags             {r.flags}")
        print(f"  planted errors    {r.caught}/{r.planted} caught ({r.error_recall:.0%})")
        for m in r.missed:
            print(f"    missed: {m}")
        print(
            f"  false alarms      {len(r.false_alarms)} clean rows flagged ERROR "
            f"({r.false_alarm_rate:.1%})"
        )
        for fa in r.false_alarms[:5]:
            print(f"    {fa}")
    verdict = "PASS" if all(r.passed() for r in reports) else "FAIL"
    print(f"\nOverall: {verdict}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--llm", choices=["fake", "anthropic"], default="fake")
    ap.add_argument("--check", action="store_true", help="exit 1 if any target is missed")
    ap.add_argument("--json", type=Path, help="also write the report as JSON")
    ap.add_argument("--data", type=Path, default=DATA, help="synthetic data folder")
    args = ap.parse_args(argv)
    if not (args.data / "golden").exists():
        sys.exit(f"No golden data in {args.data}. Run data/synthetic/generate.py first.")

    llm = build_llm(args.llm)
    reports = [evaluate(c, llm, args.data) for c in FILES]
    print_report(reports, llm)
    if args.json:
        out = [
            {**asdict(r), "micro_f1": r.micro_f1, "min_f1": r.min_f1,
             "error_recall": r.error_recall, "false_alarm_rate": r.false_alarm_rate,
             "passed": r.passed(), "fields": {k: {"precision": s.precision, "recall": s.recall,
             "f1": s.f1} for k, s in r.fields.items()}}
            for r in reports
        ]  # fmt: skip
        args.json.write_text(json.dumps({"model": llm.model, "reports": out}, indent=2))
    if args.check and not all(r.passed() for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

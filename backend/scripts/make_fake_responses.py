"""Build adapters/fake_responses.json from the synthetic golden mappings.

Run after data/synthetic/generate.py:
    uv run python scripts/make_fake_responses.py
"""

from __future__ import annotations

import json
from pathlib import Path

from onboarding.domain.profiling.profiler import header_fingerprint, read_table

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "synthetic" / "out"
FILES = {
    "custodian_a": ("custodian_a_transactions.csv", "csv"),
    "custodian_b": ("custodian_b_umsaetze.csv", "csv"),
    "custodian_c": ("custodian_c_txns.xlsx", "xlsx"),
}
DEST = ROOT / "backend" / "src" / "onboarding" / "adapters" / "fake_responses.json"


def main() -> None:
    golden = json.loads((OUT / "golden" / "mappings.json").read_text(encoding="utf-8"))
    replies = {}
    for custodian, (name, kind) in FILES.items():
        df = read_table((OUT / name).read_bytes(), kind)  # type: ignore[arg-type]
        used = set()
        fields = []
        for target, spec in golden[custodian].items():
            ops = []
            for op in spec["ops"]:
                if op["op"] == "lookup":
                    pairs = [{"from": k, "to": v} for k, v in op["table"].items()]
                    op = {"op": "lookup", "table": pairs}
                if op["op"] == "to_decimal" and "decimal_sep" not in op:
                    op = {**op, "decimal_sep": "."}
                ops.append(op)
            if spec["source"]:
                used.add(spec["source"])
            fields.append(
                {"target": target, "source": spec["source"], "ops": ops,
                 "confidence": 0.95, "rationale": "canned reply from golden set"}
            )  # fmt: skip
        replies[header_fingerprint(df.columns)] = {
            "fields": fields,
            "unmapped_source_columns": [c for c in df.columns if c not in used],
        }
    DEST.write_text(json.dumps(replies, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(replies)} replies to {DEST}")


if __name__ == "__main__":
    main()

"""Deterministic transform engine: applies an approved mapping to every raw row.

Pure functions only. The same mapping and the same file always give the same output, which is
what makes the result testable and auditable (ADR-002). A cell that cannot be transformed does
not stop the file: its value becomes None and the error is kept for validation to flag.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from onboarding.domain.transform.ops import OpError, Value, apply_ops

RawRow = dict[str, str | None]


@dataclass
class TransformedRow:
    row_no: int  # 1-based position in the source file (header excluded)
    data: dict[str, str | None]
    op_errors: dict[str, str] = field(default_factory=dict)


def _render(v: Value) -> str | None:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return format(v, "f")
    return str(v)


def transform_row(body: dict[str, Any], raw: RawRow, row_no: int) -> TransformedRow:
    out = TransformedRow(row_no=row_no, data={})
    for name, spec in body.items():
        src = spec["source"]
        try:
            out.data[name] = _render(apply_ops(raw.get(src) if src else None, spec["ops"]))
        except OpError as e:
            out.data[name] = None
            out.op_errors[name] = str(e)
    return out


def transform_rows(body: dict[str, Any], rows: list[RawRow]) -> list[TransformedRow]:
    return [transform_row(body, r, i + 1) for i, r in enumerate(rows)]

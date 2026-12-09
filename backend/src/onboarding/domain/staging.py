"""Transform, validate and score a whole file with an approved mapping. Pure, no I/O.

Used by the worker's transform step and by the eval harness, so both measure the same code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from onboarding.domain.scoring.scorer import Flag, low_confidence_fields, score
from onboarding.domain.transform.engine import RawRow, transform_rows
from onboarding.domain.validation.rules import validate


@dataclass(frozen=True)
class StagedRow:
    row_no: int
    data: dict[str, str | None]
    flag: Flag
    reasons: list[str]


def stage(body: dict[str, Any], rows: list[RawRow], target: dict[str, Any]) -> list[StagedRow]:
    transformed = transform_rows(body, rows)
    findings = validate(transformed, target)
    low = low_confidence_fields(body)
    out = []
    for t, fs in zip(transformed, findings, strict=True):
        s = score(fs, low)
        out.append(StagedRow(t.row_no, t.data, s.flag, s.reasons))
    return out


def counts(rows: list[StagedRow]) -> dict[str, int]:
    c = {"OK": 0, "WARN": 0, "ERROR": 0}
    for r in rows:
        c[r.flag] += 1
    return c

"""Confidence scorer: turns validation findings into one flag per row, with reasons.

ERROR  a hard rule failed; the row cannot be exported until an analyst corrects it.
WARN   the row is plausible but needs a look (unusual value, or a low-confidence mapping).
OK     nothing to review.

The reasons list is what the reviewer sees, so each one names the rule and the problem.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from onboarding.domain.validation.rules import Finding

Flag = Literal["OK", "WARN", "ERROR"]
LOW_CONFIDENCE = 0.7


@dataclass(frozen=True)
class Score:
    flag: Flag
    reasons: list[str]


def low_confidence_fields(body: dict[str, Any]) -> list[str]:
    """Target fields whose mapping the model was unsure about."""
    return sorted(n for n, s in body.items() if float(s.get("confidence", 1.0)) < LOW_CONFIDENCE)


def score(findings: list[Finding], low_conf: list[str] | None = None) -> Score:
    reasons = [f.reason() for f in findings]
    reasons += [f"mapping: low confidence for {name}" for name in low_conf or []]
    if any(f.severity == "ERROR" for f in findings):
        return Score("ERROR", reasons)
    if reasons:
        return Score("WARN", reasons)
    return Score("OK", [])

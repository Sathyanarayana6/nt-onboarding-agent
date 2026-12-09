"""Confidence scorer: turns validation findings into one flag per row, with reasons.

ERROR  a hard rule failed; the row cannot be exported until an analyst corrects it.
WARN   the row is plausible but needs a look (an unusual value).
OK     nothing to review.

The reasons list is what the reviewer sees, so each one names the rule and the problem.
Mapping confidence is not scored per row: a low-confidence field is a warning on the mapping,
settled once when a person approves it, not a flag on every row of every file.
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


def score(findings: list[Finding]) -> Score:
    reasons = [f.reason() for f in findings]
    if any(f.severity == "ERROR" for f in findings):
        return Score("ERROR", reasons)
    if reasons:
        return Score("WARN", reasons)
    return Score("OK", [])

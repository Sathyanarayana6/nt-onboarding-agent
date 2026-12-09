"""Data minimization: what of a file profile may leave the tenant in a prompt.

Kept: column names, inferred types and formats, statistics, code values (needed to build lookup
tables; only short code-like tokens), and dates (needed to tell DD.MM from MM.DD; low sensitivity
on their own).
Masked: every other sample keeps only its shape (digits -> 9, letters -> x/X), so account numbers,
amounts, identifiers and free text never reach the model. Masking free text also defuses prompt
injection hidden in comment fields.
"""

from __future__ import annotations

import re
from typing import Any

MAX_SAMPLES = 8
MAX_LEN = 32
_CODE = re.compile(r"[A-Za-z0-9_./-]{1,16}")


def mask_value(v: str) -> str:
    v = v[:MAX_LEN]
    v = re.sub(r"[0-9]", "9", v)
    v = re.sub(r"[a-z]", "x", v)
    return re.sub(r"[A-Z]", "X", v)


def _mask_amount(v: str) -> str:
    """'USD 1234.50' -> 'USD 9999.99': a leading ISO currency code is a code, not data."""
    m = re.fullmatch(r"([A-Z]{3}) (.*)", v)
    return f"{m.group(1)} {mask_value(m.group(2))}" if m else mask_value(v)


def mask_profile(profile: dict[str, Any]) -> dict[str, Any]:
    cols = []
    for c in profile["columns"]:
        kind = c["inferred_type"]
        samples = [s for s in c["samples"] if s][:MAX_SAMPLES]
        if kind == "date":
            shown = [s[:MAX_LEN] for s in samples]
        elif kind == "code":
            # Low-cardinality free text (e.g. a comment column) is not a code: mask it.
            shown = [s if _CODE.fullmatch(s) else mask_value(s) for s in c.get("codes", [])]
        elif kind == "currency_amount":
            shown = [_mask_amount(s) for s in samples]
        else:
            shown = [mask_value(s) for s in samples]
        col = {k: c[k] for k in ("name", "inferred_type", "formats", "null_pct", "distinct")}
        if "has_negative" in c:
            col["has_negative"] = c["has_negative"]
        col["codes" if kind == "code" else "sample_shapes"] = shown
        cols.append(col)
    return {
        "header_fingerprint": profile["header_fingerprint"],
        "row_count": profile["row_count"],
        "columns": cols,
    }

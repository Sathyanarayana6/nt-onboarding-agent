"""Standard-format export: CSV bytes plus a manifest the receiving system can verify. Pure.

Formula injection: a cell that starts with = + - @ (or a tab / carriage return) can run as a
formula when someone opens the CSV in Excel. Such text cells are prefixed with a single quote.
Number and date columns are validated before export, so they are left untouched (a quote
would corrupt them).
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Iterable, Mapping
from typing import Any

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
NUMERIC_TYPES = {"decimal", "date"}
FORMAT_VERSION = 1


def escape_cell(value: str | None, field_type: str) -> str:
    if value is None:
        return ""
    if field_type not in NUMERIC_TYPES and value.startswith(FORMULA_START):
        return "'" + value
    return value


def render_csv(rows: Iterable[Mapping[str, str | None]], target: dict[str, Any]) -> bytes:
    fields = target["fields"]
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow([f["name"] for f in fields])
    for row in rows:
        w.writerow([escape_cell(row.get(f["name"]), f["type"]) for f in fields])
    return buf.getvalue().encode("utf-8")


def build_manifest(
    *,
    data: bytes,
    row_count: int,
    target: dict[str, Any],
    source: dict[str, Any],
    review: dict[str, Any],
) -> dict[str, Any]:
    """What was exported, from what, and who signed it off. The checksum covers the CSV bytes."""
    return {
        "format": "standard_transaction_csv",
        "format_version": FORMAT_VERSION,
        "schema": {"name": target["name"], "version": target["version"]},
        "columns": [f["name"] for f in target["fields"]],
        "row_count": row_count,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "source": source,
        "review": review,
    }

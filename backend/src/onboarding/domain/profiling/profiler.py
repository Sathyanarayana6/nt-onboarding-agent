"""Read a custodian file into string columns and profile each column.

All values are kept as text so original formats (dates, decimal commas) are visible to the
mapping step. Nothing here calls an LLM.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime
from typing import Any

import polars as pl

from onboarding.domain.ingestion.sniff import FileKind

SAMPLE_SIZE = 20
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y%m%d", "%d-%b-%Y", "%Y/%m/%d"]
_NUM_DOT = re.compile(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$|^-?\d+(\.\d+)?$")
_NUM_COMMA = re.compile(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$|^-?\d+(,\d+)?$")


def read_table(data: bytes, kind: FileKind) -> pl.DataFrame:
    if kind == "xlsx":
        df = pl.read_excel(io.BytesIO(data), engine="calamine", infer_schema_length=0)
    else:
        text = _decode(data)
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        df = pl.read_csv(
            io.StringIO(text),
            separator=dialect.delimiter,
            infer_schema=False,
            truncate_ragged_lines=True,
        )
    # Everything as trimmed strings; integers read from Excel lose their ".0".
    return df.select(
        pl.col(c).cast(pl.Utf8).str.strip_chars().str.replace(r"^(-?\d+)\.0$", "${1}").alias(c)
        for c in df.columns
    )


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def header_fingerprint(columns: list[str]) -> str:
    norm = "|".join(c.strip().lower() for c in columns)
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


def _date_formats(values: list[str]) -> list[str]:
    hits = []
    for fmt in DATE_FORMATS:
        ok = 0
        for v in values:
            try:
                datetime.strptime(v, fmt)  # noqa: DTZ007 - dates only, no time zone
                ok += 1
            except ValueError:
                pass
        if values and ok == len(values):
            hits.append(fmt)
    return hits


def infer_column(values: list[str]) -> dict[str, Any]:
    """Infer type and formats from non-empty sample values."""
    if not values:
        return {"inferred_type": "empty", "formats": []}
    fmts = _date_formats(values)
    if fmts:
        return {"inferred_type": "date", "formats": fmts}
    if all(_NUM_DOT.match(v) for v in values):
        integer = all(re.fullmatch(r"-?\d+", v) for v in values)
        return {
            "inferred_type": "integer" if integer else "decimal",
            "formats": ["decimal_sep=."],
            "has_negative": any(v.startswith("-") for v in values),
        }
    if all(_NUM_COMMA.match(v) for v in values):
        return {
            "inferred_type": "decimal",
            "formats": ["decimal_sep=,"],
            "has_negative": any(v.startswith("-") for v in values),
        }
    if all(re.fullmatch(r"[A-Z]{3} -?[\d.,]+", v) for v in values):
        return {"inferred_type": "currency_amount", "formats": ["CCY AMOUNT"]}
    return {"inferred_type": "text", "formats": []}


def profile(df: pl.DataFrame) -> dict[str, Any]:
    cols = []
    n = df.height
    for c in df.columns:
        s = df.get_column(c)
        non_null = s.drop_nulls().filter(s.drop_nulls() != "")
        values = non_null.to_list()
        # infer over a spread-out sample, not just the head
        step = max(1, len(values) // 200)
        sample_for_infer = values[::step][:200]
        distinct = non_null.n_unique()
        info = infer_column(sample_for_infer)
        if info["inferred_type"] == "text" and distinct <= 20 and n >= 40:
            info["inferred_type"] = "code"
            info["codes"] = sorted(non_null.unique().to_list())
        cols.append(
            {
                "name": c,
                **info,
                "null_pct": round(100 * (n - len(values)) / n, 2) if n else 0.0,
                "distinct": distinct,
                "max_len": max((len(v) for v in values), default=0),
                "samples": values[:SAMPLE_SIZE],
            }
        )
    return {
        "row_count": n,
        "header_fingerprint": header_fingerprint(df.columns),
        "columns": cols,
    }

"""Deterministic transform operations: the only vocabulary a mapping may use.

The LLM may only *choose* among these ops and their parameters; it never runs code.
Each op takes and returns a cell value. Failures raise OpError, which becomes a row flag.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

Value = str | Decimal | None


class OpError(ValueError):
    """A cell value could not be transformed."""


def _parse_date(v: Value, p: Mapping[str, Any]) -> Value:
    if v is None or v == "":
        return None
    try:
        return datetime.strptime(str(v), p["format"]).date().isoformat()  # noqa: DTZ007
    except ValueError as e:
        raise OpError(f"date {v!r} does not match {p['format']}") from e


def _lookup(v: Value, p: Mapping[str, Any]) -> Value:
    if v is None or v == "":
        return None
    table: Mapping[str, str] = p["table"]
    if str(v) not in table:
        raise OpError(f"code {v!r} not in lookup table")
    return table[str(v)]


def _to_decimal(v: Value, p: Mapping[str, Any]) -> Value:
    if v is None or v == "":
        return None
    if isinstance(v, Decimal):
        return v
    s = str(v).strip().replace(" ", "")
    if p.get("decimal_sep", ".") == ",":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation as e:
        raise OpError(f"not a number: {v!r}") from e


def _abs(v: Value, p: Mapping[str, Any]) -> Value:
    if v is None:
        return None
    if not isinstance(v, Decimal):
        raise OpError("abs needs a number; put to_decimal first")
    return abs(v)


def _constant(v: Value, p: Mapping[str, Any]) -> Value:
    return str(p["value"])


def _split(v: Value, p: Mapping[str, Any]) -> Value:
    if v is None or v == "":
        return None
    parts = str(v).split(p["sep"])
    try:
        return parts[int(p["index"])].strip()
    except IndexError as e:
        raise OpError(f"{v!r} has no part {p['index']} when split on {p['sep']!r}") from e


OpFn = Callable[[Value, Mapping[str, Any]], Value]

# op name -> (function, required params, optional params)
OPS: dict[str, tuple[OpFn, set[str], set[str]]] = {
    "parse_date": (_parse_date, {"format"}, set()),
    "lookup": (_lookup, {"table"}, set()),
    "to_decimal": (_to_decimal, set(), {"decimal_sep"}),
    "abs": (_abs, set(), set()),
    "constant": (_constant, {"value"}, set()),
    "split": (_split, {"sep", "index"}, set()),
}


def apply_ops(value: Value, ops: list[dict[str, Any]]) -> Value:
    for op in ops:
        fn = OPS[op["op"]][0]
        value = fn(value, op)
    return value

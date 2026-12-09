"""Mapping specification: the JSON schema the LLM must fill, and strict validation of its answer.

The model's output is untrusted. `normalize` checks every target field, source column, op and
parameter against allow-lists before anything is stored. Anything else is rejected.
"""

from __future__ import annotations

from typing import Any

from onboarding.domain.transform.ops import OPS, OpError, apply_ops


class MappingInvalid(ValueError):
    """The proposed mapping breaks a hard rule and cannot be shown for review."""


def _op_schemas() -> list[dict[str, Any]]:
    def obj(name: str, props: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"op": {"type": "string", "const": name}, **props},
            "required": ["op", *props.keys()],
            "additionalProperties": False,
        }

    pair = {
        "type": "object",
        "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
        "required": ["from", "to"],
        "additionalProperties": False,
    }
    return [
        obj("parse_date", {"format": {"type": "string", "description": "Python strptime format"}}),
        obj("lookup", {"table": {"type": "array", "items": pair}}),
        obj("to_decimal", {"decimal_sep": {"type": "string", "enum": [".", ","]}}),
        obj("abs", {}),
        obj("constant", {"value": {"type": "string"}}),
        obj("split", {"sep": {"type": "string"}, "index": {"type": "integer"}}),
    ]


def llm_output_schema(target: dict[str, Any]) -> dict[str, Any]:
    """JSON schema for structured output (no numeric bounds: the API does not support them)."""
    names = [f["name"] for f in target["fields"]]
    field = {
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": names},
            "source": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "ops": {"type": "array", "items": {"anyOf": _op_schemas()}},
            "confidence": {"type": "number", "description": "0.0 to 1.0"},
            "rationale": {"type": "string"},
        },
        "required": ["target", "source", "ops", "confidence", "rationale"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "fields": {"type": "array", "items": field},
            "unmapped_source_columns": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["fields", "unmapped_source_columns"],
        "additionalProperties": False,
    }


def _clean_op(op: dict[str, Any], target_field: dict[str, Any]) -> dict[str, Any]:
    name = op.get("op")
    if name not in OPS:
        raise MappingInvalid(f"op {name!r} is not allowed")
    _, required, optional = OPS[name]
    params = {k: v for k, v in op.items() if k != "op"}
    if missing := required - params.keys():
        raise MappingInvalid(f"op {name} is missing {sorted(missing)}")
    if extra := params.keys() - required - optional:
        raise MappingInvalid(f"op {name} has unknown params {sorted(extra)}")
    if name == "lookup":
        allowed = target_field.get("values")
        if not allowed:
            # Lookups translate codes into a fixed vocabulary. On a free field (currency,
            # security_id, ...) a lookup could quietly "correct" bad source values, hiding
            # them from validation, and the approved mapping would keep doing it for every
            # later file with this layout.
            raise MappingInvalid(
                f"{target_field['name']}: lookup is only allowed on fields with a fixed list "
                "of values; map other fields as-is and let validation flag bad values"
            )
        table = params["table"]
        if isinstance(table, list):  # LLM form: [{from, to}] -> stored form: {from: to}
            table = {str(p["from"]): str(p["to"]) for p in table}
        if bad := set(table.values()) - set(allowed):
            raise MappingInvalid(f"lookup maps to values outside {allowed}: {sorted(bad)}")
        params["table"] = table
    if name == "split":
        params["index"] = int(params["index"])
    return {"op": name, **params}


def normalize(
    llm_out: dict[str, Any], profile: dict[str, Any], target: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Validate the model's answer. Returns (mapping body, warnings). Raises MappingInvalid."""
    columns = {c["name"] for c in profile["columns"]}
    fields = {f["name"]: f for f in target["fields"]}
    body: dict[str, Any] = {}
    warnings: list[str] = []
    for item in llm_out.get("fields", []):
        name = item.get("target")
        if name not in fields:
            raise MappingInvalid(f"unknown target field {name!r}")
        if name in body:
            raise MappingInvalid(f"target field {name} mapped twice")
        src = item.get("source")
        if src is not None and src not in columns:
            raise MappingInvalid(f"{name}: source column {src!r} is not in the file")
        ops = [_clean_op(o, fields[name]) for o in item.get("ops", [])]
        if src is None and not any(o["op"] == "constant" for o in ops):
            raise MappingInvalid(f"{name}: no source column and no constant")
        conf = max(0.0, min(1.0, float(item.get("confidence", 0.0))))
        if conf < 0.7:
            warnings.append(f"{name}: low confidence {conf:.2f}")
        body[name] = {"source": src, "ops": ops, "confidence": conf,
                      "rationale": str(item.get("rationale", ""))[:500]}  # fmt: skip
    for name, f in fields.items():
        if name not in body:
            if f.get("required"):
                raise MappingInvalid(f"required target field {name} is not mapped")
            warnings.append(f"{name}: not mapped")
    return body, warnings


def preview(body: dict[str, Any], rows: list[dict[str, str | None]]) -> list[dict[str, Any]]:
    """Apply a mapping to a few raw rows so the reviewer sees real before/after values."""
    out = []
    for i, row in enumerate(rows):
        result: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for name, spec in body.items():
            raw = row.get(spec["source"]) if spec["source"] else None
            try:
                v = apply_ops(raw, spec["ops"])
                result[name] = None if v is None else str(v)
            except OpError as e:
                result[name] = None
                errors[name] = str(e)
        out.append({"row_no": i + 1, "output": result, "errors": errors})
    return out

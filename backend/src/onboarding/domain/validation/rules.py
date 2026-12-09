"""Validation rules for transformed rows. One class per rule, each small and unit-tested.

Row rules look at one row; file rules look across rows (for example duplicate references).
A rule never changes data: it only returns findings. The scorer turns findings into a flag.
Rules skip values another rule already reports (a bad date is reported once, by TypeCheck).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from onboarding.domain.transform.engine import TransformedRow
from onboarding.domain.validation.currencies import ISO_4217
from onboarding.domain.validation.identifiers import is_valid_cusip, is_valid_isin

Severity = Literal["WARN", "ERROR"]
TXN_TYPES = ("BUY", "SELL", "DIV", "INT", "FEE")
AMOUNT_FIELDS = ("quantity", "price", "gross_amount", "fees", "net_amount")
MAX_SETTLE_LAG_DAYS = 10


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Severity
    message: str
    field: str | None = None

    def reason(self) -> str:
        return f"{self.rule}: {self.message}"


def _dec(v: str | None) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(v)
    except InvalidOperation:
        return None


def _date(v: str | None) -> date | None:
    if v is None:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


class RowRule(Protocol):
    name: str

    def check(self, row: TransformedRow) -> list[Finding]: ...


class FileRule(Protocol):
    name: str

    def check_file(self, rows: list[TransformedRow]) -> dict[int, list[Finding]]: ...


class TransformErrors:
    """A mapping op failed on this cell (bad date format, code missing from a lookup, ...)."""

    name = "transform"

    def check(self, row: TransformedRow) -> list[Finding]:
        return [Finding(self.name, "ERROR", f"{f}: {msg}", f) for f, msg in row.op_errors.items()]


class RequiredFields:
    name = "required"

    def __init__(self, target: dict[str, Any]) -> None:
        self.fields = [f["name"] for f in target["fields"] if f.get("required")]

    def check(self, row: TransformedRow) -> list[Finding]:
        return [
            Finding(self.name, "ERROR", f"{f} is empty", f)
            for f in self.fields
            if row.data.get(f) in (None, "") and f not in row.op_errors
        ]


class TypeCheck:
    """Values have the target type: ISO dates, decimals, and allowed enum values."""

    name = "type"

    def __init__(self, target: dict[str, Any]) -> None:
        self.fields = target["fields"]

    def check(self, row: TransformedRow) -> list[Finding]:
        out = []
        for f in self.fields:
            v = row.data.get(f["name"])
            if v in (None, ""):
                continue
            if f["type"] == "date" and _date(v) is None:
                out.append(Finding(self.name, "ERROR", f"{f['name']} {v!r} is not an ISO date"))
            elif f["type"] == "decimal" and _dec(v) is None:
                out.append(Finding(self.name, "ERROR", f"{f['name']} {v!r} is not a number"))
            elif f["type"] == "enum" and v not in f["values"]:
                out.append(Finding(self.name, "ERROR", f"{f['name']} {v!r} not in {f['values']}"))
        return out


class SecurityIdCheckDigit:
    name = "security_id"

    def check(self, row: TransformedRow) -> list[Finding]:
        sid, kind = row.data.get("security_id"), row.data.get("security_id_type")
        if not sid or kind not in ("ISIN", "CUSIP"):
            return []
        ok = is_valid_isin(sid) if kind == "ISIN" else is_valid_cusip(sid)
        if ok:
            return []
        return [Finding(self.name, "ERROR", f"{sid} is not a valid {kind}", "security_id")]


class CurrencyCode:
    name = "currency"

    def check(self, row: TransformedRow) -> list[Finding]:
        ccy = row.data.get("currency")
        if not ccy or ccy in ISO_4217:
            return []
        return [Finding(self.name, "ERROR", f"{ccy!r} is not an ISO 4217 code", "currency")]


class NonNegativeAmounts:
    """The standard format carries direction in txn_type, so amounts are never negative."""

    name = "sign"

    def check(self, row: TransformedRow) -> list[Finding]:
        out = []
        for f in AMOUNT_FIELDS:
            d = _dec(row.data.get(f))
            if d is not None and d < 0:
                out.append(Finding(self.name, "ERROR", f"{f} is negative ({d})", f))
        return out


class SettlementDate:
    name = "settlement"

    def check(self, row: TransformedRow) -> list[Finding]:
        trade, settle = _date(row.data.get("trade_date")), _date(row.data.get("settle_date"))
        if trade is None or settle is None:
            return []
        if settle < trade:
            msg = f"settles {settle} before trade date {trade}"
            return [Finding(self.name, "ERROR", msg, "settle_date")]
        if (settle - trade).days > MAX_SETTLE_LAG_DAYS:
            msg = f"settles {(settle - trade).days} days after trade"
            return [Finding(self.name, "WARN", msg, "settle_date")]
        return []


class AmountsReconcile:
    """gross = quantity x price for trades; net = gross + fees (BUY) or gross - fees (others)."""

    name = "amounts"
    CENT = Decimal("0.01")

    def check(self, row: TransformedRow) -> list[Finding]:
        d = {f: _dec(row.data.get(f)) for f in AMOUNT_FIELDS}
        kind = row.data.get("txn_type")
        qty, price, gross, fees, net = (d[f] for f in AMOUNT_FIELDS)
        out = []
        if kind in ("BUY", "SELL") and None not in (qty, price, gross):
            assert qty is not None and price is not None and gross is not None
            expected = qty * price
            tol = max(self.CENT, abs(expected) * Decimal("0.0001"))
            if abs(expected - gross) > tol:
                msg = f"gross {gross} != quantity x price {expected.quantize(self.CENT)}"
                out.append(Finding(self.name, "ERROR", msg, "gross_amount"))
        if kind in TXN_TYPES and None not in (gross, fees, net):
            assert gross is not None and fees is not None and net is not None
            expected_net = gross + fees if kind == "BUY" else gross - fees
            if abs(expected_net - net) > self.CENT:
                msg = f"net {net} != {expected_net} from gross and fees"
                out.append(Finding(self.name, "ERROR", msg, "net_amount"))
        return out


class DuplicateReference:
    name = "duplicate"

    def check_file(self, rows: list[TransformedRow]) -> dict[int, list[Finding]]:
        first: dict[str, int] = {}
        out: dict[int, list[Finding]] = {}
        for r in rows:
            ref = r.data.get("external_ref")
            if not ref:
                continue
            if ref in first:
                msg = f"external_ref {ref} repeats row {first[ref]}"
                out[r.row_no] = [Finding(self.name, "ERROR", msg, "external_ref")]
            else:
                first[ref] = r.row_no
        return out


def default_rules(target: dict[str, Any]) -> tuple[list[RowRule], list[FileRule]]:
    row_rules: list[RowRule] = [
        TransformErrors(), RequiredFields(target), TypeCheck(target), SecurityIdCheckDigit(),
        CurrencyCode(), NonNegativeAmounts(), SettlementDate(), AmountsReconcile(),
    ]  # fmt: skip
    return row_rules, [DuplicateReference()]


def validate(rows: list[TransformedRow], target: dict[str, Any]) -> list[list[Finding]]:
    """Findings for each row, in row order."""
    row_rules, file_rules = default_rules(target)
    findings = [[f for rule in row_rules for f in rule.check(r)] for r in rows]
    index = {r.row_no: i for i, r in enumerate(rows)}
    for fr in file_rules:
        for row_no, fs in fr.check_file(rows).items():
            findings[index[row_no]].extend(fs)
    return findings

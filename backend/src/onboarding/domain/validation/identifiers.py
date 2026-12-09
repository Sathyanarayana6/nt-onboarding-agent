"""Security identifier check digits (ISIN: ISO 6166, CUSIP)."""

import re

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_CUSIP_RE = re.compile(r"^[A-Z0-9]{8}[0-9]$")


def _char_value(c: str) -> int:
    return int(c) if c.isdigit() else ord(c) - ord("A") + 10


def isin_check_digit(body11: str) -> str:
    """Check digit for the first 11 characters of an ISIN (Luhn over expanded digits)."""
    digits = "".join(str(_char_value(c)) for c in body11.upper())
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:  # rightmost digit of the body is doubled
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def is_valid_isin(value: str) -> bool:
    v = value.strip().upper()
    return bool(_ISIN_RE.match(v)) and isin_check_digit(v[:11]) == v[11]


def cusip_check_digit(body8: str) -> str:
    total = 0
    for i, c in enumerate(body8.upper()):
        if c.isdigit():
            v = int(c)
        elif c.isalpha():
            v = ord(c) - ord("A") + 10
        else:
            v = {"*": 36, "@": 37, "#": 38}[c]
        if i % 2 == 1:
            v *= 2
        total += v // 10 + v % 10
    return str((10 - total % 10) % 10)


def is_valid_cusip(value: str) -> bool:
    v = value.strip().upper()
    return bool(_CUSIP_RE.match(v)) and cusip_check_digit(v[:8]) == v[8]


def cusip_to_us_isin(cusip: str) -> str:
    body = "US" + cusip.upper()
    return body + isin_check_digit(body)

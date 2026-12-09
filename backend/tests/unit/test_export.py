import csv
import hashlib
import io

import pytest

from onboarding.domain.export.standard_csv import build_manifest, escape_cell, render_csv
from onboarding.domain.mapping.target import load_target


@pytest.mark.parametrize(
    ("value", "kind", "out"),
    [
        ('=HYPERLINK("http://x")', "string", '\'=HYPERLINK("http://x")'),
        ("+1+1", "string", "'+1+1"),
        ("-2+3", "string", "'-2+3"),
        ("@SUM(A1)", "string", "'@SUM(A1)"),
        ("\tcmd", "string", "'\tcmd"),
        ("A-123", "string", "A-123"),
        ("-12.50", "decimal", "-12.50"),  # numbers are validated, never quoted
        ("2024-01-02", "date", "2024-01-02"),
        (None, "string", ""),
    ],
)
def test_escape_cell(value: str | None, kind: str, out: str) -> None:
    assert escape_cell(value, kind) == out


def test_render_and_manifest() -> None:
    target = load_target()
    names = [f["name"] for f in target["fields"]]
    row = {n: "x" for n in names} | {"account_id": "=cmd|' /C calc'!A0", "quantity": "10"}
    data = render_csv([row], target)
    got = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    assert got[0] == names
    assert got[1][names.index("account_id")] == "'=cmd|' /C calc'!A0"
    assert got[1][names.index("quantity")] == "10"
    m = build_manifest(data=data, row_count=1, target=target, source={"f": 1}, review={})
    assert m["sha256"] == hashlib.sha256(data).hexdigest() and m["row_count"] == 1
    assert m["columns"] == names and m["schema"] == {"name": target["name"], "version": 1}

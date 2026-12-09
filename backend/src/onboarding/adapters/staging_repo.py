"""Staged rows in Postgres. Bulk insert uses COPY: one round trip for the whole file."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from onboarding.domain.staging import StagedRow


def replace_rows(conn: Connection, file_id: str, rows: list[StagedRow]) -> int:
    """Delete any earlier staging of this file (re-transform), then COPY the new rows in.

    Runs inside the caller's transaction, so a crash leaves the old rows untouched.
    """
    params = {"f": file_id}
    conn.execute(
        text(
            "DELETE FROM row_decision WHERE row_id IN "
            "(SELECT id FROM staged_row WHERE file_id = CAST(:f AS uuid))"
        ),
        params,
    )
    conn.execute(text("DELETE FROM staged_row WHERE file_id = CAST(:f AS uuid)"), params)
    raw: Any = conn.connection.driver_connection  # psycopg connection, same transaction
    with (
        raw.cursor() as cur,
        cur.copy("COPY staged_row (file_id, row_no, data, flag, reasons) FROM STDIN") as cp,
    ):
        cp.set_types(["uuid", "int4", "jsonb", "text", "text[]"])
        fid = UUID(file_id)
        for r in rows:
            cp.write_row((fid, r.row_no, Jsonb(r.data), r.flag, r.reasons))
    return len(rows)


def list_rows(
    conn: Connection, file_id: str, flag: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT id, row_no, data, flag, reasons, decision FROM staged_row "
            "WHERE file_id = CAST(:f AS uuid) AND (CAST(:flag AS text) IS NULL OR flag = :flag) "
            "ORDER BY row_no LIMIT :n OFFSET :o"
        ),
        {"f": file_id, "flag": flag, "n": limit, "o": offset},
    ).mappings()
    return [dict(r) for r in rows]

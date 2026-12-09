"""Application service: onboarding cases and file intake."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo, queue_pg
from onboarding.domain.ingestion.sniff import sniff
from onboarding.ports.blob import BlobStore


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


def create_case(conn: Connection, actor: str, client_ref: str, prior_custodian: str) -> str:
    case_id = str(
        conn.execute(
            text(
                "INSERT INTO onboarding_case (client_ref, prior_custodian, created_by) "
                "VALUES (:c, :p, :u) RETURNING id"
            ),
            {"c": client_ref, "p": prior_custodian, "u": actor},
        ).scalar_one()
    )
    audit_repo.append(
        conn, actor, "CASE_CREATED", "case", case_id,
        {"case_id": case_id, "client_ref": client_ref, "prior_custodian": prior_custodian},
    )  # fmt: skip
    return case_id


def get_case(conn: Connection, case_id: str) -> dict[str, Any]:
    row = (
        conn.execute(
            text("SELECT * FROM onboarding_case WHERE id = CAST(:id AS uuid)"), {"id": case_id}
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound(f"case {case_id}")
    files = (
        conn.execute(
            text(
                "SELECT f.id, f.filename, f.kind, f.size_bytes, f.row_count, f.status, "
                "f.mapping_id, f.created_at, m.version AS mapping_version, "
                "EXISTS (SELECT 1 FROM audit_event a WHERE a.entity = 'file' "
                "  AND a.entity_id = f.id::text AND a.action = 'MAPPING_REUSED') "
                "AS mapping_reused, "
                "e.sha256 AS export_sha256, e.row_count AS export_rows "
                "FROM source_file f LEFT JOIN mapping m ON m.id = f.mapping_id "
                "LEFT JOIN export e ON e.file_id = f.id "
                "WHERE f.case_id = CAST(:id AS uuid) ORDER BY f.created_at"
            ),
            {"id": case_id},
        )
        .mappings()
        .all()
    )
    counts = {
        str(r.file_id): {"ok": r.ok, "warn": r.warn, "error": r.error,
                         "open_errors": r.error, "open_warnings": r.open_warn}
        for r in conn.execute(
            text(
                "SELECT r.file_id, count(*) FILTER (WHERE flag='OK') AS ok, "
                "count(*) FILTER (WHERE flag='WARN') AS warn, "
                "count(*) FILTER (WHERE flag='ERROR') AS error, "
                "count(*) FILTER (WHERE flag='WARN' AND decision IS NULL) AS open_warn "
                "FROM staged_row r JOIN source_file f ON f.id = r.file_id "
                "WHERE f.case_id = CAST(:id AS uuid) GROUP BY r.file_id"
            ),
            {"id": case_id},
        )
    }  # fmt: skip
    approvals = (
        conn.execute(
            text("SELECT approver, decision, comment, at FROM approval "
                 "WHERE case_id = CAST(:id AS uuid) ORDER BY at"),
            {"id": case_id},
        ).mappings().all()
    )  # fmt: skip
    return {
        **dict(row),
        "files": [{**dict(f), "rows": counts.get(str(f["id"]))} for f in files],
        "approvals": [dict(a) for a in approvals],
    }


def list_cases(conn: Connection) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                "SELECT c.*, count(f.id) AS file_count FROM onboarding_case c "
                "LEFT JOIN source_file f ON f.case_id = c.id "
                "GROUP BY c.id ORDER BY c.created_at DESC"
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def add_file(
    conn: Connection,
    blobs: BlobStore,
    container: str,
    actor: str,
    case_id: str,
    filename: str,
    data: bytes,
    max_bytes: int,
) -> dict[str, str]:
    # FOR SHARE: a concurrent submit (FOR UPDATE) waits for this upload, or this waits for it.
    status = conn.execute(
        text("SELECT status FROM onboarding_case WHERE id = CAST(:id AS uuid) FOR SHARE"),
        {"id": case_id},
    ).scalar()
    if status is None:
        raise NotFound(f"case {case_id}")
    if status != "OPEN":
        raise Conflict(f"case is {status}; files can only be added to an OPEN case")
    s = sniff(data, max_bytes)
    dup = conn.execute(
        text("SELECT id FROM source_file WHERE case_id = CAST(:c AS uuid) AND sha256 = :h"),
        {"c": case_id, "h": s.sha256},
    ).scalar()
    if dup:
        raise Conflict(f"same file already uploaded to this case (file {dup})")
    blob_name = f"{s.sha256}.{s.kind}"
    blobs.put(container, blob_name, data)  # content-addressed: safe to write before the row
    file_id = str(
        conn.execute(
            text(
                "INSERT INTO source_file (case_id, filename, kind, blob_name, sha256, size_bytes) "
                "VALUES (CAST(:c AS uuid), :fn, :k, :b, :h, :n) RETURNING id"
            ),
            {"c": case_id, "fn": filename[:255], "k": s.kind, "b": blob_name, "h": s.sha256,
             "n": s.size_bytes},
        ).scalar_one()
    )  # fmt: skip
    queue_pg.enqueue(conn, file_id, "profile")
    audit_repo.append(
        conn, actor, "FILE_RECEIVED", "file", file_id,
        {"case_id": case_id, "filename": filename, "sha256": s.sha256, "kind": s.kind},
    )  # fmt: skip
    return {"file_id": file_id, "kind": s.kind, "sha256": s.sha256}


def get_file(conn: Connection, file_id: str) -> dict[str, Any]:
    row = (
        conn.execute(
            text("SELECT * FROM source_file WHERE id = CAST(:id AS uuid)"), {"id": file_id}
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound(f"file {file_id}")
    return dict(row)


def get_profile(conn: Connection, file_id: str) -> dict[str, Any]:
    body = conn.execute(
        text("SELECT body FROM profile WHERE file_id = CAST(:id AS uuid)"), {"id": file_id}
    ).scalar()
    if body is None:
        raise NotFound(f"profile for file {file_id}")
    return dict(body)


def get_mapping(conn: Connection, file_id: str) -> dict[str, Any]:
    row = (
        conn.execute(
            text(
                "SELECT m.id, m.custodian, m.header_fingerprint, m.version, m.status, m.body, "
                "m.preview, m.model, m.prompt_version, m.proposed_by, m.approved_by, m.created_at "
                "FROM source_file f JOIN mapping m ON m.id = f.mapping_id "
                "WHERE f.id = CAST(:id AS uuid)"
            ),
            {"id": file_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound(f"mapping for file {file_id}")
    return dict(row)


def get_export(conn: Connection, blobs: BlobStore, container: str, file_id: str,
               part: str, actor: str) -> tuple[bytes, str]:  # fmt: skip
    """Return (bytes, download name) for a file's export CSV or manifest. Downloads are audited."""
    e = conn.execute(
        text(
            "SELECT e.blob_name, e.manifest_blob, e.case_id, f.filename FROM export e "
            "JOIN source_file f ON f.id = e.file_id WHERE e.file_id = CAST(:id AS uuid)"
        ),
        {"id": file_id},
    ).first()
    if e is None:
        raise NotFound(f"export for file {file_id}")
    audit_repo.append(conn, actor, "EXPORT_DOWNLOADED", "file", file_id,
                      {"case_id": str(e.case_id), "part": part})  # fmt: skip
    stem = e.filename.rsplit(".", 1)[0]
    if part == "manifest":
        return blobs.get(container, e.manifest_blob), f"{stem}.standard.manifest.json"
    return blobs.get(container, e.blob_name), f"{stem}.standard.csv"

"""Application service: exception review (row corrections and acceptances) and go-live approval."""

from __future__ import annotations

from typing import Any, Literal

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo, queue_pg
from onboarding.domain.mapping.target import load_target
from onboarding.domain.review.rules import (
    FileProgress,
    check_go_live_approver,
    check_ready,
)
from onboarding.domain.scoring.scorer import score
from onboarding.domain.transform.engine import TransformedRow
from onboarding.domain.validation.rules import Finding, default_rules
from onboarding.services.cases import Conflict, NotFound

SYSTEM_ACTORS = ("system:worker", "system:mapping-agent")


def _row(conn: Connection, row_id: int) -> Any:
    r = conn.execute(
        text(
            "SELECT r.id, r.file_id, r.row_no, r.data, r.flag, r.reasons, r.decision, "
            "f.case_id, c.status AS case_status FROM staged_row r "
            "JOIN source_file f ON f.id = r.file_id JOIN onboarding_case c ON c.id = f.case_id "
            "WHERE r.id = :id FOR UPDATE OF r FOR SHARE OF c"
        ),
        {"id": row_id},
    ).first()
    if r is None:
        raise NotFound(f"row {row_id}")
    if r.case_status != "OPEN":
        raise Conflict(f"case is {r.case_status}; rows can no longer change")
    return r


def _record(
    conn: Connection, r: Any, actor: str, action: str, after: dict[str, Any], note: str
) -> None:
    conn.execute(
        text(
            "INSERT INTO row_decision (row_id, actor, action, before, after, note) "
            "VALUES (:r, :a, :act, :b, :af, :n)"
        ),
        {"r": r.id, "a": actor, "act": action, "n": note[:1000],
         "b": Jsonb({"data": r.data, "flag": r.flag, "reasons": list(r.reasons)}),
         "af": Jsonb(after)},
    )  # fmt: skip


def correct_row(
    conn: Connection, row_id: int, actor: str, changes: dict[str, str | None], note: str = ""
) -> dict[str, Any]:
    """Apply an analyst's fix to a staged row and re-validate it with the same rules."""
    target = load_target()
    allowed = {f["name"] for f in target["fields"]}
    if not changes or (bad := set(changes) - allowed):
        raise Conflict(f"unknown or missing fields: {sorted(bad) if changes else 'none'}")
    r = _row(conn, row_id)
    data = {**r.data, **{k: (v.strip() if isinstance(v, str) else v) or None
                         for k, v in changes.items()}}  # fmt: skip
    row_rules, _ = default_rules(target)
    t = TransformedRow(r.row_no, data)
    findings = [f for rule in row_rules for f in rule.check(t)]
    ref = data.get("external_ref")
    if ref:
        dup = conn.execute(
            text(
                "SELECT row_no FROM staged_row WHERE file_id = :f AND id <> :id "
                "AND data->>'external_ref' = :ref ORDER BY row_no LIMIT 1"
            ),
            {"f": r.file_id, "id": r.id, "ref": ref},
        ).scalar()
        if dup is not None:
            findings.append(Finding("duplicate", "ERROR", f"external_ref {ref} repeats row {dup}"))
    s = score(findings)
    conn.execute(
        text(
            "UPDATE staged_row SET data=:d, flag=:fl, reasons=:rs, decision='CORRECTED' "
            "WHERE id=:id"
        ),
        {"d": Jsonb(data), "fl": s.flag, "rs": s.reasons, "id": r.id},
    )
    _record(conn, r, actor, "CORRECTED", {"data": data, "flag": s.flag, "reasons": s.reasons},
            note)  # fmt: skip
    audit_repo.append(
        conn, actor, "ROW_CORRECTED", "row", str(r.id),
        {"case_id": str(r.case_id), "file_id": str(r.file_id), "row_no": r.row_no,
         "fields": sorted(changes), "flag_before": r.flag, "flag_after": s.flag},
    )  # fmt: skip
    return {"row_id": r.id, "flag": s.flag, "reasons": s.reasons, "data": data}


def accept_row(conn: Connection, row_id: int, actor: str, note: str = "") -> dict[str, Any]:
    """Accept a WARN row as it is. ERROR rows cannot be accepted: they must be corrected."""
    r = _row(conn, row_id)
    if r.flag == "ERROR":
        raise Conflict("ERROR rows cannot be accepted as they are; correct them first")
    if not note.strip():
        raise Conflict("say why the row is acceptable (note is required)")
    conn.execute(text("UPDATE staged_row SET decision='ACCEPTED' WHERE id=:id"), {"id": r.id})
    _record(conn, r, actor, "ACCEPTED", {"decision": "ACCEPTED"}, note)
    audit_repo.append(
        conn, actor, "ROW_ACCEPTED", "row", str(r.id),
        {"case_id": str(r.case_id), "file_id": str(r.file_id), "row_no": r.row_no,
         "flag": r.flag, "note": note[:200]},
    )  # fmt: skip
    return {"row_id": r.id, "decision": "ACCEPTED"}


def progress(conn: Connection, case_id: str) -> list[FileProgress]:
    rows = conn.execute(
        text(
            "SELECT f.id, f.status, "
            "count(r.id) FILTER (WHERE r.flag = 'ERROR') AS errors, "
            "count(r.id) FILTER (WHERE r.flag = 'WARN' AND r.decision IS NULL) AS warnings "
            "FROM source_file f LEFT JOIN staged_row r ON r.file_id = f.id "
            "WHERE f.case_id = CAST(:c AS uuid) GROUP BY f.id, f.status ORDER BY f.id"
        ),
        {"c": case_id},
    ).all()
    return [FileProgress(str(r.id), r.status, r.errors, r.warnings) for r in rows]


def _case(conn: Connection, case_id: str) -> Any:
    c = conn.execute(
        text("SELECT id, status, submitted_by FROM onboarding_case "
             "WHERE id = CAST(:id AS uuid) FOR UPDATE"),
        {"id": case_id},
    ).first()  # fmt: skip
    if c is None:
        raise NotFound(f"case {case_id}")
    return c


def submit(conn: Connection, case_id: str, actor: str) -> dict[str, Any]:
    c = _case(conn, case_id)
    if c.status != "OPEN":
        raise Conflict(f"case is {c.status}; only OPEN cases can be submitted")
    files = progress(conn, case_id)
    check_ready(files)  # raises NotReady with every open item
    conn.execute(
        text(
            "UPDATE onboarding_case SET status='READY_FOR_APPROVAL', submitted_by=:u, "
            "submitted_at=now() WHERE id = CAST(:id AS uuid)"
        ),
        {"u": actor, "id": case_id},
    )
    audit_repo.append(conn, actor, "CASE_SUBMITTED", "case", case_id,
                      {"case_id": case_id, "files": len(files)})  # fmt: skip
    return {"case_id": case_id, "status": "READY_FOR_APPROVAL"}


def reviewers(conn: Connection, case_id: str) -> set[str]:
    """Everyone who did review work on the case: they cannot also approve go-live."""
    rows = conn.execute(
        text(
            "SELECT d.actor FROM row_decision d JOIN staged_row r ON r.id = d.row_id "
            "JOIN source_file f ON f.id = r.file_id WHERE f.case_id = CAST(:c AS uuid) "
            "UNION SELECT m.approved_by FROM mapping m JOIN source_file f ON f.mapping_id = m.id "
            "WHERE f.case_id = CAST(:c AS uuid) AND m.approved_by IS NOT NULL "
            "UNION SELECT m.proposed_by FROM mapping m JOIN source_file f ON f.mapping_id = m.id "
            "WHERE f.case_id = CAST(:c AS uuid) "
            "UNION SELECT submitted_by FROM onboarding_case "
            "WHERE id = CAST(:c AS uuid) AND submitted_by IS NOT NULL"
        ),
        {"c": case_id},
    ).scalars()
    return {a for a in rows if a not in SYSTEM_ACTORS}


def decide(
    conn: Connection,
    case_id: str,
    actor: str,
    decision: Literal["APPROVED", "REJECTED"],
    comment: str = "",
) -> dict[str, Any]:
    c = _case(conn, case_id)
    if c.status != "READY_FOR_APPROVAL":
        raise Conflict(f"case is {c.status}; only submitted cases can be decided")
    check_go_live_approver(actor, reviewers(conn, case_id))
    if decision == "APPROVED":
        check_ready(progress(conn, case_id))  # nothing may have changed since submission
    if decision == "REJECTED" and not comment.strip():
        raise Conflict("a rejection needs a comment saying what to fix")
    conn.execute(
        text(
            "INSERT INTO approval (case_id, approver, decision, comment) "
            "VALUES (CAST(:c AS uuid), :a, :d, :cm)"
        ),
        {"c": case_id, "a": actor, "d": decision, "cm": comment[:1000]},
    )
    new_status = "APPROVED" if decision == "APPROVED" else "OPEN"
    conn.execute(
        text(
            "UPDATE onboarding_case SET status=:s, "
            "submitted_by = CASE WHEN :s = 'OPEN' THEN NULL ELSE submitted_by END "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"s": new_status, "id": case_id},
    )
    audit_repo.append(conn, actor, f"CASE_{decision}", "case", case_id,
                      {"case_id": case_id, "comment": comment[:200]})  # fmt: skip
    if decision == "APPROVED":
        for fp in progress(conn, case_id):
            queue_pg.enqueue(conn, fp.file_id, "export")
    return {"case_id": case_id, "status": new_status}

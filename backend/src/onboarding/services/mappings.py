"""Application service: mapping approval (maker-checker) and the staged rows it produces."""

from __future__ import annotations

from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo, queue_pg
from onboarding.services.cases import Conflict, NotFound


class SameActor(PermissionError):
    """Maker-checker: whoever proposed or last edited a mapping cannot approve it."""


def approve(conn: Connection, mapping_id: str, actor: str) -> dict[str, object]:
    """Approve a proposed mapping, retire the older approved version, and transform its files."""
    m = conn.execute(
        text(
            "SELECT id, custodian, header_fingerprint, version, status, proposed_by FROM mapping "
            "WHERE id = CAST(:id AS uuid) FOR UPDATE"
        ),
        {"id": mapping_id},
    ).first()
    if m is None:
        raise NotFound(f"mapping {mapping_id}")
    if m.status != "PROPOSED":
        raise Conflict(f"mapping is {m.status}, only PROPOSED can be approved")
    if m.proposed_by == actor:
        raise SameActor("you proposed this mapping; another person must approve it")
    conn.execute(
        text(
            "UPDATE mapping SET status='RETIRED' WHERE header_fingerprint=:h "
            "AND status='APPROVED' AND id <> CAST(:id AS uuid)"
        ),
        {"h": m.header_fingerprint, "id": mapping_id},
    )
    conn.execute(
        text(
            "UPDATE mapping SET status='APPROVED', approved_by=:u, approved_at=now() "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"u": actor, "id": mapping_id},
    )
    updated = conn.execute(
        text(
            "UPDATE source_file SET status='MAPPING_APPROVED' "
            "WHERE mapping_id = CAST(:id AS uuid) AND status = 'MAPPING_PROPOSED' "
            "RETURNING id, case_id"
        ),
        {"id": mapping_id},
    ).all()
    files = [str(r.id) for r in updated]
    case_ids = sorted({str(r.case_id) for r in updated})
    for fid in files:
        queue_pg.enqueue(conn, fid, "transform")
    audit_repo.append(
        conn, actor, "MAPPING_APPROVED", "mapping", mapping_id,
        {"version": m.version, "custodian": m.custodian, "files": files, "case_ids": case_ids},
    )  # fmt: skip
    return {"mapping_id": mapping_id, "status": "APPROVED", "files_queued": files}

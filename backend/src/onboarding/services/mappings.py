"""Application service: mapping approval (maker-checker) and the staged rows it produces."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo, queue_pg
from onboarding.domain.mapping.spec import MappingInvalid, normalize, preview
from onboarding.domain.mapping.target import load_target
from onboarding.domain.profiling.profiler import read_table
from onboarding.domain.review.rules import check_mapping_approver
from onboarding.ports.blob import BlobStore
from onboarding.services.cases import Conflict, NotFound

PREVIEW_ROWS = 5

__all__ = ["MappingInvalid", "approve", "propose_edit"]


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
    check_mapping_approver(actor, m.proposed_by)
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


def propose_edit(
    conn: Connection,
    blobs: BlobStore,
    container: str,
    file_id: str,
    actor: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """An analyst's edited (or hand-written) mapping becomes a new PROPOSED version.

    It goes through the same strict validation as the model's proposal. The editor becomes
    the proposer, so maker-checker stops them approving their own edit.
    """
    f = conn.execute(
        text(
            "SELECT f.case_id, f.kind, f.blob_name, f.header_fingerprint, f.status, "
            "c.prior_custodian, c.status AS case_status, p.body AS profile FROM source_file f "
            "JOIN onboarding_case c ON c.id = f.case_id "
            "JOIN profile p ON p.file_id = f.id WHERE f.id = CAST(:id AS uuid) "
            "FOR UPDATE OF f FOR SHARE OF c"
        ),
        {"id": file_id},
    ).first()
    if f is None:
        raise NotFound(f"profiled file {file_id}")
    if f.case_status != "OPEN":
        raise Conflict(f"case is {f.case_status}; its mappings can no longer be changed")
    if f.status not in ("MAPPING_PROPOSED", "NEEDS_MANUAL_MAPPING", "MAPPING_APPROVED",
                        "IN_REVIEW"):  # fmt: skip
        raise Conflict(f"file is {f.status}; its mapping can no longer be changed")
    decided = conn.execute(
        text(
            "SELECT count(*) FROM row_decision d JOIN staged_row r ON r.id = d.row_id "
            "WHERE r.file_id = CAST(:id AS uuid)"
        ),
        {"id": file_id},
    ).scalar_one()
    if decided:
        raise Conflict("rows of this file were already corrected or accepted; "
                       "changing the mapping would discard that work")  # fmt: skip

    llm_form = {
        "fields": [
            {"target": name, "source": spec.get("source"), "ops": spec.get("ops", []),
             "confidence": 1.0, "rationale": str(spec.get("rationale") or f"edited by {actor}")}
            for name, spec in fields.items()
        ]
    }  # fmt: skip
    body, warnings = normalize(llm_form, f.profile, load_target())  # raises MappingInvalid
    df = read_table(blobs.get(container, f.blob_name), f.kind)
    pv = {"rows": preview(body, df.head(PREVIEW_ROWS).to_dicts()), "warnings": warnings}

    conn.execute(
        text(
            "UPDATE mapping SET status='RETIRED' WHERE header_fingerprint=:h AND status='PROPOSED'"
        ),
        {"h": f.header_fingerprint},
    )
    mapping_id = str(
        conn.execute(
            text(
                "INSERT INTO mapping (custodian, header_fingerprint, version, status, body, "
                "preview, model, prompt_version, proposed_by) "
                "SELECT :c, :h, COALESCE(MAX(version), 0) + 1, 'PROPOSED', CAST(:b AS jsonb), "
                "CAST(:p AS jsonb), 'human', NULL, :by FROM mapping WHERE header_fingerprint = :h "
                "RETURNING id"
            ),
            {"c": f.prior_custodian, "h": f.header_fingerprint, "b": json.dumps(body),
             "p": json.dumps(pv), "by": actor},
        ).scalar_one()
    )  # fmt: skip
    # This file, plus other files of the same layout still waiting for a mapping.
    moved = conn.execute(
        text(
            "UPDATE source_file SET status='MAPPING_PROPOSED', mapping_id=CAST(:m AS uuid) "
            "WHERE id = CAST(:f AS uuid) OR (header_fingerprint = :h "
            "AND status IN ('MAPPING_PROPOSED','NEEDS_MANUAL_MAPPING')) RETURNING id, case_id"
        ),
        {"m": mapping_id, "f": file_id, "h": f.header_fingerprint},
    ).all()
    conn.execute(text("DELETE FROM staged_row WHERE file_id = CAST(:f AS uuid)"), {"f": file_id})
    audit_repo.append(
        conn, actor, "MAPPING_EDITED", "mapping", mapping_id,
        {"file_id": file_id, "files": [str(r.id) for r in moved],
         "case_ids": sorted({str(r.case_id) for r in moved}), "warnings": len(warnings)},
    )  # fmt: skip
    return {"mapping_id": mapping_id, "status": "PROPOSED", "warnings": warnings}

"""Application service: pipeline steps run by the worker. Each step is idempotent."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo, queue_pg, staging_repo
from onboarding.domain.mapping import masking, prompt
from onboarding.domain.mapping.spec import MappingInvalid, llm_output_schema, normalize, preview
from onboarding.domain.mapping.target import load_target
from onboarding.domain.profiling.profiler import profile, read_table
from onboarding.domain.staging import counts, stage
from onboarding.ports.blob import BlobStore
from onboarding.ports.llm import LLMError, LLMPort

WORKER = "system:worker"
AGENT = "system:mapping-agent"
PREVIEW_ROWS = 5


@dataclass
class PipelineDeps:
    blobs: BlobStore
    raw_container: str
    llm: LLMPort


def _file(conn: Connection, file_id: str) -> Any:
    return conn.execute(
        text(
            "SELECT f.case_id, f.kind, f.blob_name, f.header_fingerprint, c.prior_custodian "
            "FROM source_file f JOIN onboarding_case c ON c.id = f.case_id "
            "WHERE f.id = CAST(:id AS uuid)"
        ),
        {"id": file_id},
    ).one()


def step_profile(conn: Connection, deps: PipelineDeps, file_id: str) -> None:
    f = _file(conn, file_id)
    df = read_table(deps.blobs.get(deps.raw_container, f.blob_name), f.kind)
    p = profile(df)
    conn.execute(
        text(
            "INSERT INTO profile (file_id, body) VALUES (CAST(:id AS uuid), CAST(:b AS jsonb)) "
            "ON CONFLICT (file_id) DO UPDATE SET body = EXCLUDED.body"
        ),
        {"id": file_id, "b": json.dumps(p)},
    )
    conn.execute(
        text(
            "UPDATE source_file SET status='PROFILED', header_fingerprint=:h, row_count=:n "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"h": p["header_fingerprint"], "n": p["row_count"], "id": file_id},
    )
    audit_repo.append(
        conn, WORKER, "PROFILE_COMPLETED", "file", file_id,
        {"case_id": str(f.case_id), "rows": p["row_count"], "columns": len(p["columns"])},
    )  # fmt: skip
    queue_pg.enqueue(conn, file_id, "map")


def _set_file(conn: Connection, file_id: str, status: str, mapping_id: str | None) -> None:
    conn.execute(
        text(
            "UPDATE source_file SET status=:s, mapping_id=CAST(:m AS uuid) "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {"s": status, "m": mapping_id, "id": file_id},
    )


def step_map(conn: Connection, deps: PipelineDeps, file_id: str) -> None:
    """Reuse an approved mapping for this layout, else ask the LLM for a proposal.

    LLM failure or an invalid proposal does not fail the job: the file moves to
    NEEDS_MANUAL_MAPPING and an analyst maps it by hand.
    """
    f = _file(conn, file_id)
    case = {"case_id": str(f.case_id)}
    reuse = conn.execute(
        text(
            "SELECT id, version FROM mapping WHERE header_fingerprint=:h AND status='APPROVED' "
            "ORDER BY version DESC LIMIT 1"
        ),
        {"h": f.header_fingerprint},
    ).first()
    if reuse is not None:
        _set_file(conn, file_id, "MAPPING_APPROVED", str(reuse.id))
        audit_repo.append(
            conn, WORKER, "MAPPING_REUSED", "file", file_id,
            {**case, "mapping_id": str(reuse.id), "version": reuse.version},
        )  # fmt: skip
        queue_pg.enqueue(conn, file_id, "transform")
        return

    p = conn.execute(
        text("SELECT body FROM profile WHERE file_id = CAST(:id AS uuid)"), {"id": file_id}
    ).scalar_one()
    target = load_target()
    try:
        reply = deps.llm.propose_mapping(
            prompt.build(masking.mask_profile(p), target), llm_output_schema(target)
        )
        body, warnings = normalize(reply, p, target)
    except (LLMError, MappingInvalid) as e:
        _set_file(conn, file_id, "NEEDS_MANUAL_MAPPING", None)
        audit_repo.append(
            conn, AGENT, "MAPPING_FAILED", "file", file_id,
            {**case, "reason": f"{type(e).__name__}: {e}"[:500], "model": deps.llm.model},
        )  # fmt: skip
        return

    df = read_table(deps.blobs.get(deps.raw_container, f.blob_name), f.kind)
    sample = df.head(PREVIEW_ROWS).to_dicts()
    pv = {"rows": preview(body, sample), "warnings": warnings}
    mapping_id = conn.execute(
        text(
            "INSERT INTO mapping (custodian, header_fingerprint, version, status, body, preview, "
            "model, prompt_version, proposed_by) "
            "SELECT :c, :h, COALESCE(MAX(version), 0) + 1, 'PROPOSED', CAST(:b AS jsonb), "
            "CAST(:p AS jsonb), :m, :pv, :by FROM mapping WHERE header_fingerprint = :h "
            "RETURNING id"
        ),
        {"c": f.prior_custodian, "h": f.header_fingerprint, "b": json.dumps(body),
         "p": json.dumps(pv), "m": deps.llm.model, "pv": prompt.PROMPT_VERSION, "by": AGENT},
    ).scalar_one()  # fmt: skip
    _set_file(conn, file_id, "MAPPING_PROPOSED", str(mapping_id))
    audit_repo.append(
        conn, AGENT, "MAPPING_PROPOSED", "mapping", str(mapping_id),
        {**case, "file_id": file_id, "model": deps.llm.model,
         "prompt_version": prompt.PROMPT_VERSION, "warnings": len(warnings)},
    )  # fmt: skip


class NotReady(RuntimeError):
    """The step cannot run yet (for example the mapping is not approved)."""


def step_transform(conn: Connection, deps: PipelineDeps, file_id: str) -> None:
    """Apply the file's approved mapping to every row, validate, score and stage the result."""
    f = conn.execute(
        text(
            "SELECT f.case_id, f.kind, f.blob_name, m.id AS mapping_id, m.version, m.status, "
            "m.body FROM source_file f JOIN mapping m ON m.id = f.mapping_id "
            "WHERE f.id = CAST(:id AS uuid)"
        ),
        {"id": file_id},
    ).first()
    if f is None or f.status != "APPROVED":
        raise NotReady(f"file {file_id} has no approved mapping")
    df = read_table(deps.blobs.get(deps.raw_container, f.blob_name), f.kind)
    rows = stage(f.body, df.to_dicts(), load_target())
    staging_repo.replace_rows(conn, file_id, rows)
    c = counts(rows)
    conn.execute(
        text("UPDATE source_file SET status='IN_REVIEW' WHERE id = CAST(:id AS uuid)"),
        {"id": file_id},
    )
    audit_repo.append(
        conn, WORKER, "TRANSFORM_COMPLETED", "file", file_id,
        {"case_id": str(f.case_id), "mapping_id": str(f.mapping_id), "version": f.version,
         "rows": len(rows), **{k.lower(): v for k, v in c.items()}},
    )  # fmt: skip


Step = Callable[[Connection, PipelineDeps, str], None]
STEPS: dict[str, Step] = {"profile": step_profile, "map": step_map, "transform": step_transform}

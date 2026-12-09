"""Application service: pipeline steps run by the worker. Each step is idempotent."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection, text

from onboarding.adapters import audit_repo
from onboarding.domain.profiling.profiler import profile, read_table
from onboarding.ports.blob import BlobStore

WORKER = "system:worker"


@dataclass
class PipelineDeps:
    blobs: BlobStore
    raw_container: str


def step_profile(conn: Connection, deps: PipelineDeps, file_id: str) -> None:
    f = conn.execute(
        text("SELECT case_id, kind, blob_name FROM source_file WHERE id = CAST(:id AS uuid)"),
        {"id": file_id},
    ).one()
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


Step = Callable[[Connection, PipelineDeps, str], None]
STEPS: dict[str, Step] = {"profile": step_profile}

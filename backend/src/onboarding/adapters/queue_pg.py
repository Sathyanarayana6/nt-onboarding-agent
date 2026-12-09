"""Postgres job queue (MVP adapter for the queue port).

Flow: services write an `outbox` row in the same transaction as their change; `relay_outbox`
turns outbox rows into `job` rows; workers claim jobs with FOR UPDATE SKIP LOCKED and a lease.
In production the relay publishes to Azure Service Bus instead (see ADR-004).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

LEASE_SECONDS = 300


@dataclass(frozen=True)
class Job:
    id: int
    file_id: str
    step: str
    attempts: int
    max_attempts: int


def enqueue(conn: Connection, file_id: str, step: str) -> None:
    """Record intent to run `step` for `file_id`, atomically with the caller's transaction."""
    conn.execute(
        text("INSERT INTO outbox (topic, payload) VALUES ('job', CAST(:p AS jsonb))"),
        {"p": json.dumps({"file_id": file_id, "step": step})},
    )


def relay_outbox(conn: Connection, batch: int = 100) -> int:
    rows = conn.execute(
        text(
            "SELECT id, payload FROM outbox WHERE published_at IS NULL "
            "ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"
        ),
        {"n": batch},
    ).all()
    for oid, payload in rows:
        # Re-running a step (e.g. transform after a mapping is approved) resets the job.
        conn.execute(
            text(
                "INSERT INTO job (file_id, step) VALUES (:f, :s) "
                "ON CONFLICT (file_id, step) DO UPDATE SET status='QUEUED', attempts=0, "
                "run_after=now(), lease_until=NULL, last_error=NULL, updated_at=now() "
                "WHERE job.status IN ('DONE','DEAD')"
            ),
            {"f": payload["file_id"], "s": payload["step"]},
        )
        conn.execute(text("UPDATE outbox SET published_at = now() WHERE id = :id"), {"id": oid})
    return len(rows)


def claim(conn: Connection) -> Job | None:
    """Claim one ready job: queued, or running with an expired lease (crashed worker)."""
    row = conn.execute(
        text(
            "SELECT id, file_id, step, attempts, max_attempts FROM job "
            "WHERE run_after <= now() AND (status = 'QUEUED' "
            "   OR (status = 'RUNNING' AND lease_until < now())) "
            "ORDER BY run_after, id LIMIT 1 FOR UPDATE SKIP LOCKED"
        )
    ).first()
    if row is None:
        return None
    conn.execute(
        text(
            "UPDATE job SET status='RUNNING', attempts = attempts + 1, "
            "lease_until = now() + make_interval(secs => :lease), updated_at = now() "
            "WHERE id = :id"
        ),
        {"id": row.id, "lease": LEASE_SECONDS},
    )
    return Job(row.id, str(row.file_id), row.step, row.attempts + 1, row.max_attempts)


def complete(conn: Connection, job_id: int) -> None:
    conn.execute(
        text("UPDATE job SET status='DONE', lease_until=NULL, updated_at=now() WHERE id=:id"),
        {"id": job_id},
    )


def fail(conn: Connection, job: Job, error: str) -> str:
    """Schedule a retry with exponential backoff, or mark DEAD (the dead-letter state)."""
    if job.attempts >= job.max_attempts:
        status, delay = "DEAD", 0
    else:
        status, delay = "QUEUED", min(2**job.attempts * 5, 600)
    conn.execute(
        text(
            "UPDATE job SET status=:st, last_error=:err, lease_until=NULL, "
            "run_after = now() + make_interval(secs => :d), updated_at=now() WHERE id=:id"
        ),
        {"st": status, "err": error[:2000], "d": delay, "id": job.id},
    )
    return status


def job_status(conn: Connection, file_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT step, status, attempts, last_error, updated_at FROM job "
            "WHERE file_id = :f ORDER BY id"
        ),
        {"f": file_id},
    ).mappings()
    return [dict(r) for r in rows]

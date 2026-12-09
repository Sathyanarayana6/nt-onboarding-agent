"""Pipeline worker: relays the outbox, claims jobs, runs steps, retries with backoff."""

from __future__ import annotations

import signal
import time
from types import FrameType

import structlog
from sqlalchemy import Engine

from onboarding.adapters import queue_pg
from onboarding.adapters.blob import AzureBlobStore
from onboarding.adapters.db import get_engine
from onboarding.adapters.llm_factory import build_llm
from onboarding.services.pipeline import STEPS, PipelineDeps
from onboarding.settings import get_settings

log = structlog.get_logger()


def run_once(engine: Engine, deps: PipelineDeps) -> bool:
    """Relay outbox and process at most one job. Returns True if a job was processed."""
    with engine.begin() as conn:
        queue_pg.relay_outbox(conn)
    with engine.begin() as conn:
        job = queue_pg.claim(conn)
    if job is None:
        return False
    log.info("job.start", job_id=job.id, step=job.step, file_id=job.file_id, attempt=job.attempts)
    try:
        step = STEPS[job.step]
        with engine.begin() as conn:  # step's writes and job completion commit together
            step(conn, deps, job.file_id)
            queue_pg.complete(conn, job.id)
        log.info("job.done", job_id=job.id, step=job.step)
    except Exception as e:  # noqa: BLE001 - any failure is retried, then dead-lettered
        with engine.begin() as conn:
            status = queue_pg.fail(conn, job, f"{type(e).__name__}: {e}")
        log.warning("job.failed", job_id=job.id, step=job.step, status=status, error=str(e))
    return True


def run() -> None:
    s = get_settings()
    deps = PipelineDeps(
        blobs=AzureBlobStore(
            s.blob_connection_string, [s.blob_container_raw, s.blob_container_exports]
        ),
        raw_container=s.blob_container_raw,
        llm=build_llm(s),
        export_container=s.blob_container_exports,
    )
    engine = get_engine()
    stopping = False

    def _stop(signum: int, frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("worker.started")
    while not stopping:
        if not run_once(engine, deps):
            time.sleep(1.0)
    log.info("worker.stopped")

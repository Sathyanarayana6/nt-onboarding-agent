"""Pipeline worker entry point (inbound adapter). Job loop is added in M2."""

import time

import structlog

log = structlog.get_logger()


def run() -> None:
    log.info("worker.started")
    while True:
        time.sleep(5)

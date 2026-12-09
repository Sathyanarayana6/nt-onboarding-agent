"""Minimal circuit breaker: after N consecutive failures, fail fast for a cool-down period."""

from __future__ import annotations

import time
from collections.abc import Callable


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    def __init__(
        self, threshold: int = 3, cooldown_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:  # fmt: skip
        self.threshold, self.cooldown_s, self._clock = threshold, cooldown_s, clock
        self.failures = 0
        self.opened_at: float | None = None

    def check(self) -> None:
        if self.opened_at is None:
            return
        if self._clock() - self.opened_at < self.cooldown_s:
            raise CircuitOpen("LLM circuit open")
        self.opened_at = None  # half-open: let one call through

    def success(self) -> None:
        self.failures, self.opened_at = 0, None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self._clock()

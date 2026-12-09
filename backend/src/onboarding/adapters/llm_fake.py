"""Fake LLM for tests, CI and demos without an API key.

Replays canned replies keyed by the file's header fingerprint (found in the prompt).
The bundled replies in fake_responses.json are derived from the synthetic golden mappings, so
they show the pipeline working, not model quality. Measure quality with the real model
(eval/run_eval.py --llm anthropic).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from onboarding.ports.llm import LLMError

DEFAULT_RESPONSES = Path(__file__).with_name("fake_responses.json")


class FakeLLM:
    model = "fake"

    def __init__(self, responses: dict[str, Any] | None = None, fail_times: int = 0) -> None:
        self._responses = (
            responses
            if responses is not None
            else json.loads(DEFAULT_RESPONSES.read_text(encoding="utf-8"))
        )
        self._fail_times = fail_times
        self.calls = 0

    def propose_mapping(self, prompt: dict[str, str], schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        if self.calls <= self._fail_times:
            raise LLMError("simulated outage")
        for fingerprint, reply in self._responses.items():
            if f'"header_fingerprint": "{fingerprint}"' in prompt["user"]:
                copy: dict[str, Any] = json.loads(json.dumps(reply))
                return copy
        raise LLMError("no recorded reply for this file layout")

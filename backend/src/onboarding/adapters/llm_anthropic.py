"""Claude adapter (Anthropic API locally; Claude in Microsoft Foundry in production).

Structured outputs constrain the reply to the mapping JSON schema. The SDK retries transient
errors with backoff; the circuit breaker stops a failing dependency from stalling the worker.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic

from onboarding.adapters.circuit import CircuitBreaker, CircuitOpen
from onboarding.ports.llm import LLMError


class AnthropicLLM:
    def __init__(
        self,
        model: str,
        api_key: str = "",
        timeout_s: float = 120.0,
        max_retries: int = 2,
        breaker: CircuitBreaker | None = None,
        client: Any = None,
    ) -> None:
        self.model = model
        # Empty key: let the SDK resolve ANTHROPIC_API_KEY or an `ant auth login` profile.
        self._client = client or anthropic.Anthropic(
            api_key=api_key or None, timeout=timeout_s, max_retries=max_retries
        )
        self._breaker = breaker or CircuitBreaker()

    def propose_mapping(self, prompt: dict[str, str], schema: dict[str, Any]) -> dict[str, Any]:
        try:
            self._breaker.check()
        except CircuitOpen as e:
            raise LLMError(str(e)) from e
        try:
            resp = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # on a policy refusal, the API retries on a fallback model
                system=prompt["system"],
                messages=[{"role": "user", "content": prompt["user"]}],
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except anthropic.APIError as e:
            self._breaker.failure()
            raise LLMError(f"{type(e).__name__}: {e}") from e
        if resp.stop_reason != "end_turn":
            self._breaker.failure()
            raise LLMError(f"model stopped with {resp.stop_reason}")
        text = next((str(getattr(b, "text", "")) for b in resp.content if b.type == "text"), "")
        try:
            out: dict[str, Any] = json.loads(text)
        except json.JSONDecodeError as e:
            self._breaker.failure()
            raise LLMError("reply was not valid JSON") from e
        self._breaker.success()
        return out

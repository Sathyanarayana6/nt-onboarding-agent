"""LLM port: the only way application code reaches a language model."""

from typing import Any, Protocol


class LLMError(Exception):
    """The model call failed after retries, was refused, or its circuit breaker is open."""


class LLMPort(Protocol):
    model: str

    def propose_mapping(self, prompt: dict[str, str], schema: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON object that matches `schema`. Raise LLMError on failure."""
        ...

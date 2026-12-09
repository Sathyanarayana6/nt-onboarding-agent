"""LLM port: the only way domain code reaches a language model."""

from typing import Any, Protocol


class LLMError(Exception):
    """The model call failed after retries, or its circuit breaker is open."""


class LLMPort(Protocol):
    def propose_mapping(self, prompt: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON object that matches `schema`. Raise LLMError on failure."""
        ...

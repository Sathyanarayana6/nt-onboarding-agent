"""Pick the LLM adapter from settings."""

from onboarding.adapters.llm_anthropic import AnthropicLLM
from onboarding.adapters.llm_fake import FakeLLM
from onboarding.ports.llm import LLMPort
from onboarding.settings import Settings


def build_llm(s: Settings) -> LLMPort:
    if s.llm_provider == "anthropic":
        return AnthropicLLM(model=s.anthropic_model, api_key=s.anthropic_api_key)
    return FakeLLM()

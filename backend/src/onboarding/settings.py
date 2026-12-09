"""Runtime configuration, read from environment variables (12-factor)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_prefix="ONB_", extra="ignore"
    )

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://onboarding:onboarding@localhost:5432/onboarding"
    blob_connection_string: str = (
        # Azurite's well-known public development credentials, not a secret.
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
        "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
        "BlobEndpoint=http://localhost:10000/devstoreaccount1;"
    )
    blob_container_raw: str = "raw"
    blob_container_exports: str = "exports"

    llm_provider: Literal["fake", "anthropic"] = "fake"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"

    auth_mode: Literal["dev_stub", "entra"] = "dev_stub"
    dev_jwt_secret: str = "dev-only-change-me-not-a-real-secret-0001"  # noqa: S105 - dev stub only; prod check refuses it

    max_upload_mb: int = 100
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env == "prod" and s.auth_mode == "dev_stub":
        raise RuntimeError("dev_stub auth must not be used in prod")
    return s

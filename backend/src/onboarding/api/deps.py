"""Wiring: adapters handed to routes through FastAPI dependencies (overridable in tests)."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Connection

from onboarding.adapters.blob import AzureBlobStore
from onboarding.adapters.db import get_engine
from onboarding.ports.blob import BlobStore
from onboarding.settings import get_settings


def db() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


@lru_cache
def _blob_store() -> AzureBlobStore:
    s = get_settings()
    return AzureBlobStore(
        s.blob_connection_string, [s.blob_container_raw, s.blob_container_exports]
    )


def blobs() -> BlobStore:
    return _blob_store()

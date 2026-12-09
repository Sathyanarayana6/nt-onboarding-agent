"""Postgres engine and transaction helper."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine

from onboarding.settings import get_settings


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    return create_engine(url or get_settings().database_url, pool_pre_ping=True)


@contextmanager
def transaction(engine: Engine | None = None) -> Iterator[Connection]:
    """One unit of work: commits on success, rolls back on any exception."""
    with (engine or get_engine()).begin() as conn:
        yield conn

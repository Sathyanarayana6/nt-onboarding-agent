"""Blob storage port."""

from typing import Protocol


class BlobStore(Protocol):
    def put(self, container: str, name: str, data: bytes) -> None: ...

    def get(self, container: str, name: str) -> bytes: ...

"""Azure Blob Storage adapter (Azurite locally)."""

import contextlib

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient


class AzureBlobStore:
    def __init__(self, connection_string: str, containers: list[str]) -> None:
        self._svc = BlobServiceClient.from_connection_string(connection_string)
        for c in containers:
            with contextlib.suppress(ResourceExistsError):
                self._svc.create_container(c)

    def put(self, container: str, name: str, data: bytes) -> None:
        # Content-addressed names make re-uploads idempotent, so overwrite is safe.
        self._svc.get_blob_client(container, name).upload_blob(data, overwrite=True)

    def get(self, container: str, name: str) -> bytes:
        return self._svc.get_blob_client(container, name).download_blob().readall()


class MemoryBlobStore:
    """In-memory store for unit tests."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], bytes] = {}

    def put(self, container: str, name: str, data: bytes) -> None:
        self.items[(container, name)] = data

    def get(self, container: str, name: str) -> bytes:
        return self.items[(container, name)]

"""Decide what an uploaded file is from its bytes, not its extension."""

import hashlib
import io
import zipfile
from dataclasses import dataclass
from typing import Literal

FileKind = Literal["csv", "xlsx"]


class RejectedFile(ValueError):
    """The upload is not an accepted file type, or is unsafe to parse."""


@dataclass(frozen=True)
class SniffResult:
    kind: FileKind
    sha256: str
    size_bytes: int


MAX_XLSX_UNCOMPRESSED = 200 * 1024 * 1024  # zip-bomb guard


def sniff(data: bytes, max_bytes: int) -> SniffResult:
    if not data:
        raise RejectedFile("empty file")
    if len(data) > max_bytes:
        raise RejectedFile(f"file larger than {max_bytes // (1024 * 1024)} MB")
    digest = hashlib.sha256(data).hexdigest()

    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
                total = sum(i.file_size for i in z.infolist())
        except zipfile.BadZipFile as e:
            raise RejectedFile("corrupt zip container") from e
        if "xl/workbook.xml" not in names:
            raise RejectedFile("zip file is not an Excel workbook")
        if total > MAX_XLSX_UNCOMPRESSED:
            raise RejectedFile("workbook expands too large")
        return SniffResult("xlsx", digest, len(data))

    head = data[:65536]
    if b"\x00" in head:
        raise RejectedFile("binary file is not CSV or XLSX")
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        try:
            head.decode("cp1252")
        except UnicodeDecodeError as e:
            raise RejectedFile("unknown text encoding") from e
    return SniffResult("csv", digest, len(data))

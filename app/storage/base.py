import uuid
from collections.abc import Awaitable, Callable
from typing import Protocol
from urllib.parse import quote

from fastapi import UploadFile

from app.core.exceptions import BadRequestError

CHUNK_SIZE = 1024 * 1024


def new_storage_key() -> str:
    """Random key: the user-supplied file name never becomes a path or an object key."""
    return uuid.uuid4().hex


def is_valid_key(key: str) -> bool:
    return len(key) == 32 and all(c in "0123456789abcdef" for c in key)


async def copy_limited(upload: UploadFile, write: Callable[[bytes], Awaitable[object]], max_bytes: int) -> int:
    """Stream the upload in 1 MB chunks and stop as soon as the size limit is exceeded."""
    size = 0
    while chunk := await upload.read(CHUNK_SIZE):
        size += len(chunk)
        if size > max_bytes:
            raise BadRequestError(f"File is larger than {max_bytes // (1024 * 1024)} MB")
        await write(chunk)
    return size


def content_disposition(file_name: str, inline: bool = False) -> str:
    """RFC 6266 header with an ASCII fallback and the UTF-8 name (Cyrillic file names survive)."""
    ascii_name = file_name.encode("ascii", "replace").decode().replace('"', "").replace("?", "_")
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(file_name)}"


class FileStorage(Protocol):
    async def startup(self) -> None: ...

    async def save(self, upload: UploadFile, max_bytes: int, content_type: str) -> tuple[str, int]:
        """Store the upload under a new random key. Returns (key, size_in_bytes)."""
        ...

    async def read(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    async def presigned_url(self, key: str, file_name: str, expires_seconds: int) -> str | None:
        """Direct, time-limited download link, or None when the backend cannot issue one."""
        ...

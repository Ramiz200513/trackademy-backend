from pathlib import Path

import anyio
from fastapi import UploadFile

from app.core.exceptions import BadRequestError, NotFoundError
from app.storage.base import copy_limited, is_valid_key, new_storage_key


class LocalFileStorage:
    """Files on the local disk under STORAGE_DIR/<key[:2]>/<key>. Good for development and single-node setups."""

    def __init__(self, root: Path) -> None:
        self.root = root

    async def startup(self) -> None:
        await anyio.Path(self.root).mkdir(parents=True, exist_ok=True)

    def path_for(self, key: str) -> Path:
        if not is_valid_key(key):
            raise BadRequestError("Invalid storage key")
        return self.root / key[:2] / key

    async def save(self, upload: UploadFile, max_bytes: int, content_type: str) -> tuple[str, int]:
        key = new_storage_key()
        path = anyio.Path(self.path_for(key))
        await path.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with await anyio.open_file(path, "wb") as out:
                size = await copy_limited(upload, out.write, max_bytes)
        except BaseException:
            await path.unlink(missing_ok=True)
            raise
        return key, size

    async def read(self, key: str) -> bytes:
        try:
            return await anyio.Path(self.path_for(key)).read_bytes()
        except FileNotFoundError as exc:
            raise NotFoundError("File content is missing") from exc

    async def delete(self, key: str) -> None:
        await anyio.Path(self.path_for(key)).unlink(missing_ok=True)

    async def presigned_url(self, key: str, file_name: str, expires_seconds: int) -> str | None:
        return None  # served through the API

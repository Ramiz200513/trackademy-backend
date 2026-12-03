"""Validating, storing and serving uploaded files."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Response, UploadFile

from app.core.config import Settings
from app.core.exceptions import BadRequestError, UnsupportedMediaTypeError
from app.core.file_types import HEAD_SIZE, detect_content_type, safe_file_name
from app.models import StoredFile, User
from app.schemas.assignment import DirectUrl, FileOut
from app.storage import FileStorage, content_disposition

logger = logging.getLogger("trackademy.files")


class FileService:
    def __init__(self, storage: FileStorage, settings: Settings, user: User) -> None:
        self.storage = storage
        self.settings = settings
        self.user = user
        self._stored_keys: list[str] = []

    async def store(self, upload: UploadFile) -> StoredFile:
        """Validate type and size, put the bytes into storage and return an unsaved StoredFile row."""
        head = await upload.read(HEAD_SIZE)
        await upload.seek(0)
        content_type = detect_content_type(head, upload.filename or "")
        if content_type is None:
            raise UnsupportedMediaTypeError("File type is not allowed")

        key, size = await self.storage.save(upload, self.settings.max_upload_bytes, content_type)
        self._stored_keys.append(key)
        if size == 0:
            raise BadRequestError("File is empty")
        return StoredFile(
            organization_id=self.user.organization_id,
            storage_key=key,
            original_file_name=safe_file_name(upload.filename),
            content_type=content_type,
            file_size=size,
            uploaded_by_id=self.user.id,
        )

    @asynccontextmanager
    async def cleanup_on_error(self) -> AsyncIterator[None]:
        """If the DB transaction fails after files were stored, remove them: no orphaned objects."""
        try:
            yield
        except BaseException:
            await self.delete_keys(self._stored_keys)
            raise
        finally:
            self._stored_keys = []

    async def delete_keys(self, keys: list[str]) -> None:
        for key in keys:
            try:
                await self.storage.delete(key)
            except Exception:  # storage hiccups must not turn a finished DB operation into an error
                logger.exception("Could not delete stored file %s", key)

    async def response(self, file: StoredFile, inline: bool | None = None) -> Response:
        content = await self.storage.read(file.storage_key)
        inline = file.is_image if inline is None else inline
        return Response(
            content,
            media_type=file.content_type,
            headers={
                # Images may be shown inline; everything else is always a download.
                "Content-Disposition": content_disposition(file.original_file_name, inline=inline),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=300",
            },
        )

    async def direct_url(self, file: StoredFile, api_path: str) -> DirectUrl:
        ttl = self.settings.presigned_url_ttl_seconds
        url = await self.storage.presigned_url(file.storage_key, file.original_file_name, ttl)
        return DirectUrl(url=url, expires_in=ttl) if url else DirectUrl(url=api_path, expires_in=None)


def file_out(file: StoredFile, download_url: str) -> FileOut:
    return FileOut(
        id=file.id,
        original_file_name=file.original_file_name,
        content_type=file.content_type,
        file_size=file.file_size,
        uploaded_at=file.created_at,
        is_image=file.is_image,
        download_url=download_url,
    )

"""File storage adapters. Services depend on the FileStorage protocol, not on where the bytes live."""

from app.core.config import Settings
from app.storage.base import FileStorage, content_disposition
from app.storage.local import LocalFileStorage


def create_storage(settings: Settings) -> FileStorage:
    if settings.storage_backend == "s3":
        from app.storage.s3 import S3FileStorage  # boto3 is imported only when S3 is used

        return S3FileStorage(settings)
    return LocalFileStorage(settings.storage_dir)


__all__ = ["FileStorage", "LocalFileStorage", "content_disposition", "create_storage"]

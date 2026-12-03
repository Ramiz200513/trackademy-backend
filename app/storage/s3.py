"""S3 / MinIO storage. boto3 is synchronous, so every network call runs in a worker thread."""

import tempfile

import boto3
from anyio import to_thread
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import UploadFile

from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.storage.base import content_disposition, copy_limited, new_storage_key

# Uploads up to this size stay in memory, bigger ones spill to a temp file.
SPOOL_MAX_BYTES = 5 * 1024 * 1024


class S3FileStorage:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.s3_bucket
        config = Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"max_attempts": 3})
        credentials = {
            "aws_access_key_id": settings.s3_access_key,
            "aws_secret_access_key": settings.s3_secret_key,
            "region_name": settings.s3_region,
            "config": config,
        }
        self.client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url, **credentials)
        # Inside docker the API talks to http://minio:9000, but the phone must get a URL it can reach.
        # The signature covers the host, so presigned URLs are created by a client bound to the public address.
        public = settings.s3_public_endpoint_url or settings.s3_endpoint_url
        self.presign_client = boto3.client("s3", endpoint_url=public, **credentials)

    async def startup(self) -> None:
        def ensure_bucket() -> None:
            try:
                self.client.head_bucket(Bucket=self.bucket)
            except ClientError:
                self.client.create_bucket(Bucket=self.bucket)

        await to_thread.run_sync(ensure_bucket)

    async def save(self, upload: UploadFile, max_bytes: int, content_type: str) -> tuple[str, int]:
        key = new_storage_key()
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX_BYTES) as buffer:

            async def write(chunk: bytes) -> None:
                buffer.write(chunk)

            size = await copy_limited(upload, write, max_bytes)
            buffer.seek(0)
            await to_thread.run_sync(
                lambda: self.client.upload_fileobj(buffer, self.bucket, key, ExtraArgs={"ContentType": content_type})
            )
        return key, size

    async def read(self, key: str) -> bytes:
        def get() -> bytes:
            try:
                return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
            except ClientError as exc:
                raise NotFoundError("File content is missing") from exc

        return await to_thread.run_sync(get)

    async def delete(self, key: str) -> None:
        await to_thread.run_sync(lambda: self.client.delete_object(Bucket=self.bucket, Key=key))

    async def presigned_url(self, key: str, file_name: str, expires_seconds: int) -> str | None:
        # Signing is local (no network call), but keep the event loop free of any boto3 work anyway.
        return await to_thread.run_sync(
            lambda: self.presign_client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentDisposition": content_disposition(file_name),
                },
                ExpiresIn=expires_seconds,
            )
        )

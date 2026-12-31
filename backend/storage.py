from datetime import timedelta
from typing import BinaryIO

import urllib3
from config import get_settings
from minio import Minio

settings = get_settings()


class FileStorage:
    def __init__(self):
        self.client = Minio(
            settings.minio_endpoint,
            http_client=urllib3.PoolManager(
                timeout=urllib3.Timeout(connect=4, read=15), retries=False
            ),
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        self.bucket = settings.minio_bucket
        self.signer = Minio(
            settings.minio_public_endpoint or settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
            region="auto"
            if "r2.cloudflarestorage.com" in settings.minio_endpoint
            else "us-east-1",
        )

    def upload_file(
        self,
        storage_key: str,
        data: BinaryIO,
        length: int,
        content_type: str = "application/octet-stream",
    ):
        self.client.put_object(
            self.bucket,
            storage_key,
            data,
            length,
            content_type=content_type,
        )

    def download_file(self, storage_key: str) -> bytes:
        response = self.client.get_object(self.bucket, storage_key)
        try:
            # Bound network reads. The decoders still need full input in memory.
            buffer = bytearray()
            maximum = settings.max_file_mb * 1024**2 + 1
            while len(buffer) < maximum:
                chunk = response.read(min(1024**2, maximum - len(buffer)))
                if not chunk:
                    break
                buffer.extend(chunk)
            return bytes(buffer)
        finally:
            response.close()
            response.release_conn()

    def get_presigned_url(
        self, storage_key: str, expires: int | timedelta = 3600
    ) -> str:
        delta = (
            expires if isinstance(expires, timedelta) else timedelta(seconds=expires)
        )
        return self.signer.presigned_get_object(self.bucket, storage_key, expires=delta)

    def delete_file(self, storage_key: str):
        self.client.remove_object(self.bucket, storage_key)


storage = FileStorage()

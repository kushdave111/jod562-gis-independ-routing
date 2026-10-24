"""Silo (S3-compatible) Object Storage Service.

Provides asynchronous, thread-pool offloaded operations for uploading,
downloading, presigning, and serving media assets (Place Photos, Satellite/Map tiles)
stored in Silo object storage.
"""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from typing import Any, BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from jod562_gis_backend.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class SiloStorageService:
    """Service to interact with Silo S3-compatible object storage."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.endpoint_url = self.settings.SILO_ENDPOINT
        self.access_key = self.settings.SILO_ACCESS_KEY
        self.secret_key = self.settings.SILO_SECRET_KEY
        self.public_bucket = self.settings.SILO_PUBLIC_BUCKET
        self.private_bucket = self.settings.SILO_PRIVATE_BUCKET
        self.region = self.settings.SILO_REGION or "us-east-1"
        self.public_url_prefix = (
            self.settings.SILO_PUBLIC_URL_PREFIX
            or f"{self.endpoint_url.rstrip('/')}/{self.public_bucket}"
            if self.endpoint_url
            else ""
        )

        # Lazy initialized boto3 client
        self._s3_client: Any | None = None

    @property
    def client(self) -> Any:
        """Returns initialized boto3 S3 client."""
        if self._s3_client is None:
            if not self.endpoint_url or not self.access_key or not self.secret_key:
                raise ValueError(
                    "Silo storage credentials are incomplete. Ensure SILO_ENDPOINT, "
                    "SILO_ACCESS_KEY, and SILO_SECRET_KEY are set."
                )

            boto_config = Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=120,
                read_timeout=300,
                retries={"max_attempts": 10, "mode": "adaptive"},
                tcp_keepalive=True,
            )

            self._s3_client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                region_name=self.region,
                config=boto_config,
            )
        return self._s3_client

    def _resolve_bucket(self, is_public: bool) -> str:
        return self.public_bucket if is_public else self.private_bucket

    def get_public_url(self, key: str) -> str:
        """Constructs direct HTTP public URL for an asset in the public bucket."""
        clean_key = key.lstrip("/")
        return f"{self.public_url_prefix.rstrip('/')}/{clean_key}"

    async def upload_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        is_public: bool = True,
        metadata: dict[str, str] | None = None,
    ) -> str:
        """Uploads raw bytes to Silo object storage.

        Returns the public URL if is_public=True, otherwise the S3 key.
        """
        clean_key = key.lstrip("/")
        bucket = self._resolve_bucket(is_public)
        extra_args: dict[str, Any] = {"ContentType": content_type}
        if metadata:
            extra_args["Metadata"] = metadata

        def _sync_upload() -> None:
            self.client.put_object(
                Bucket=bucket,
                Key=clean_key,
                Body=data,
                **extra_args,
            )

        await asyncio.to_thread(_sync_upload)
        logger.info(
            "Uploaded %d bytes to Silo (bucket=%s, key=%s, public=%s)",
            len(data),
            bucket,
            clean_key,
            is_public,
        )

        return self.get_public_url(clean_key) if is_public else clean_key

    async def upload_file(
        self,
        key: str,
        file_obj: BinaryIO,
        content_type: str = "application/octet-stream",
        is_public: bool = True,
        metadata: dict[str, str] | None = None,
    ) -> str:
        """Uploads a file-like stream object to Silo."""
        data = file_obj.read()
        return await self.upload_bytes(
            key=key,
            data=data,
            content_type=content_type,
            is_public=is_public,
            metadata=metadata,
        )

    async def download_bytes(self, key: str, is_public: bool = True) -> bytes:
        """Downloads an object from Silo and returns its bytes."""
        clean_key = key.lstrip("/")
        bucket = self._resolve_bucket(is_public)

        def _sync_download() -> bytes:
            response = self.client.get_object(Bucket=bucket, Key=clean_key)
            return response["Body"].read()

        try:
            return await asyncio.to_thread(_sync_download)
        except ClientError as exc:
            logger.error(
                "Failed to download key %s from %s: %s", clean_key, bucket, exc
            )
            raise

    async def generate_presigned_url(
        self,
        key: str,
        is_public: bool = False,
        expires_in: int = 3600,
        client_method: str = "get_object",
    ) -> str:
        """Generates a presigned URL for downloading or uploading directly."""
        clean_key = key.lstrip("/")
        bucket = self._resolve_bucket(is_public)

        def _sync_presign() -> str:
            return self.client.generate_presigned_url(
                ClientMethod=client_method,
                Params={"Bucket": bucket, "Key": clean_key},
                ExpiresIn=expires_in,
            )

        return await asyncio.to_thread(_sync_presign)

    async def delete_object(self, key: str, is_public: bool = True) -> bool:
        """Deletes an object from Silo."""
        clean_key = key.lstrip("/")
        bucket = self._resolve_bucket(is_public)

        def _sync_delete() -> None:
            self.client.delete_object(Bucket=bucket, Key=clean_key)

        try:
            await asyncio.to_thread(_sync_delete)
            return True
        except ClientError as exc:
            logger.error("Failed to delete key %s from %s: %s", clean_key, bucket, exc)
            return False

    async def check_connection(self) -> dict[str, Any]:
        """Tests connection to Silo and verifies access to public and private buckets."""

        def _sync_check() -> dict[str, Any]:
            status: dict[str, Any] = {
                "endpoint": self.endpoint_url,
                "provider": self.settings.STORAGE_PROVIDER,
                "public_bucket": {"name": self.public_bucket, "accessible": False},
                "private_bucket": {"name": self.private_bucket, "accessible": False},
                "connected": False,
            }
            try:
                # Test public bucket
                self.client.head_bucket(Bucket=self.public_bucket)
                status["public_bucket"]["accessible"] = True
            except Exception as e:
                status["public_bucket"]["error"] = str(e)

            try:
                # Test private bucket
                self.client.head_bucket(Bucket=self.private_bucket)
                status["private_bucket"]["accessible"] = True
            except Exception as e:
                status["private_bucket"]["error"] = str(e)

            status["connected"] = (
                status["public_bucket"]["accessible"]
                or status["private_bucket"]["accessible"]
            )
            return status

        return await asyncio.to_thread(_sync_check)


@lru_cache
def get_storage_service() -> SiloStorageService:
    """Dependency provider returning singleton SiloStorageService."""
    return SiloStorageService()

from unittest.mock import MagicMock, patch

import pytest

from jod562_gis_backend.core.config import Settings
from jod562_gis_backend.services.storage import SiloStorageService


@pytest.fixture
def mock_settings():
    return Settings(
        STORAGE_PROVIDER="silo",
        SILO_ENDPOINT="https://storage.easycater.co.in",
        SILO_ACCESS_KEY="mock_access_key",
        SILO_SECRET_KEY="mock_secret_key",
        SILO_PUBLIC_BUCKET="jod562-gis-public",
        SILO_PRIVATE_BUCKET="jod562-gis-private",
        SILO_REGION="us-east-1",
        SILO_PUBLIC_URL_PREFIX="https://storage.easycater.co.in/jod562-gis-public",
    )


@pytest.fixture
def storage_service(mock_settings):
    svc = SiloStorageService(settings=mock_settings)
    return svc


def test_public_url_generation(storage_service):
    url = storage_service.get_public_url("places/photos/photo_123.jpg")
    assert (
        url
        == "https://storage.easycater.co.in/jod562-gis-public/places/photos/photo_123.jpg"
    )


@pytest.mark.asyncio
async def test_upload_bytes_public(storage_service):
    mock_boto = MagicMock()
    with patch.object(storage_service, "_s3_client", mock_boto):
        result = await storage_service.upload_bytes(
            key="places/photos/photo_1.jpg",
            data=b"imagebytes",
            content_type="image/jpeg",
            is_public=True,
        )
        assert (
            result
            == "https://storage.easycater.co.in/jod562-gis-public/places/photos/photo_1.jpg"
        )
        mock_boto.put_object.assert_called_once_with(
            Bucket="jod562-gis-public",
            Key="places/photos/photo_1.jpg",
            Body=b"imagebytes",
            ContentType="image/jpeg",
        )


@pytest.mark.asyncio
async def test_upload_bytes_private(storage_service):
    mock_boto = MagicMock()
    with patch.object(storage_service, "_s3_client", mock_boto):
        result = await storage_service.upload_bytes(
            key="tiles/india.mbtiles",
            data=b"tilebytes",
            content_type="application/x-sqlite3",
            is_public=False,
        )
        assert result == "tiles/india.mbtiles"
        mock_boto.put_object.assert_called_once_with(
            Bucket="jod562-gis-private",
            Key="tiles/india.mbtiles",
            Body=b"tilebytes",
            ContentType="application/x-sqlite3",
        )


@pytest.mark.asyncio
async def test_download_bytes(storage_service):
    mock_boto = MagicMock()
    body_mock = MagicMock()
    body_mock.read.return_value = b"downloaded_content"
    mock_boto.get_object.return_value = {"Body": body_mock}

    with patch.object(storage_service, "_s3_client", mock_boto):
        data = await storage_service.download_bytes("places/test.jpg", is_public=True)
        assert data == b"downloaded_content"
        mock_boto.get_object.assert_called_once_with(
            Bucket="jod562-gis-public",
            Key="places/test.jpg",
        )


@pytest.mark.asyncio
async def test_presigned_url(storage_service):
    mock_boto = MagicMock()
    mock_boto.generate_presigned_url.return_value = (
        "https://storage.easycater.co.in/signed"
    )

    with patch.object(storage_service, "_s3_client", mock_boto):
        url = await storage_service.generate_presigned_url(
            key="secure/file.pdf",
            is_public=False,
            expires_in=600,
        )
        assert url == "https://storage.easycater.co.in/signed"
        mock_boto.generate_presigned_url.assert_called_once_with(
            ClientMethod="get_object",
            Params={"Bucket": "jod562-gis-private", "Key": "secure/file.pdf"},
            ExpiresIn=600,
        )


@pytest.mark.asyncio
async def test_check_connection(storage_service):
    mock_boto = MagicMock()
    mock_boto.head_bucket.return_value = {}

    with patch.object(storage_service, "_s3_client", mock_boto):
        status = await storage_service.check_connection()
        assert status["connected"] is True
        assert status["public_bucket"]["accessible"] is True
        assert status["private_bucket"]["accessible"] is True


def test_silo_tiles_sync_check_remote_status():
    from jod562_gis_backend.scripts.silo_tiles_sync import check_remote_status

    with patch(
        "jod562_gis_backend.scripts.silo_tiles_sync.get_storage_service"
    ) as mock_get_svc:
        mock_svc = MagicMock()
        mock_svc.client.head_object.return_value = {
            "ContentLength": 1024 * 1024 * 10,
            "LastModified": "2026-10-23",
            "ETag": '"abc123etag"',
        }
        mock_get_svc.return_value = mock_svc

        exists = check_remote_status(
            bucket="jod562-gis-private", key="tiles/test.mbtiles"
        )
        assert exists is True
        mock_svc.client.head_object.assert_called_once_with(
            Bucket="jod562-gis-private", Key="tiles/test.mbtiles"
        )

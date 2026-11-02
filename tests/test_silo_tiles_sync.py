import time
from unittest.mock import MagicMock, patch

from jod562_gis_backend.scripts.silo_tiles_sync import (
    ThrottledBytesIO,
    TokenBucketRateLimiter,
    format_bytes,
)


def test_format_bytes():
    assert format_bytes(500) == "500.00 B"
    assert format_bytes(1024) == "1.00 KB"
    assert format_bytes(1024 * 1024) == "1.00 MB"
    assert format_bytes(1024 * 1024 * 1024 * 2.5) == "2.50 GB"


def test_token_bucket_disabled():
    limiter = TokenBucketRateLimiter(None)
    assert not limiter.enabled
    t0 = time.monotonic()
    limiter.throttle(1000000)
    assert time.monotonic() - t0 < 0.05

    limiter_zero = TokenBucketRateLimiter(0)
    assert not limiter_zero.enabled


def test_token_bucket_rate_limiting():
    # 2 MB/sec rate limit
    limiter = TokenBucketRateLimiter(2.0)
    assert limiter.enabled
    assert limiter.capacity == 2.0 * 1024 * 1024 * 0.5  # 1MB capacity

    # Initial tokens are available (up to capacity)
    t0 = time.monotonic()
    # Consume 1MB (equal to burst capacity)
    limiter.throttle(1024 * 1024)
    # Should be near instantaneous since tokens were pre-filled
    assert time.monotonic() - t0 < 0.1

    # Now tokens are 0. Consuming another 512KB requires ~0.25s
    t1 = time.monotonic()
    limiter.throttle(512 * 1024)
    elapsed = time.monotonic() - t1
    assert 0.15 <= elapsed <= 0.40


def test_throttled_bytes_io():
    data = b"Hello Enterprise GIS!" * 1000
    limiter = TokenBucketRateLimiter(10.0)

    progress_calls = []

    def on_read(n: int):
        progress_calls.append(n)

    stream = ThrottledBytesIO(data, limiter=limiter, on_read=on_read)
    assert len(stream.getvalue()) == len(data)

    read_chunk = stream.read(100)
    assert len(read_chunk) == 100
    assert progress_calls == [100]

    all_rest = stream.read()
    assert len(all_rest) == len(data) - 100
    assert sum(progress_calls) == len(data)


@patch("jod562_gis_backend.scripts.silo_tiles_sync.get_storage_service")
def test_check_remote_status_exists(mock_get_storage):
    mock_client = MagicMock()
    mock_client.head_object.return_value = {
        "ContentLength": 1024 * 1024 * 100,
        "LastModified": "2026-11-02",
        "ETag": '"abc123etag"',
    }
    mock_get_storage.return_value.client = mock_client

    from jod562_gis_backend.scripts.silo_tiles_sync import check_remote_status

    assert (
        check_remote_status(bucket="jod562-gis-private", key="tiles/test.mbtiles")
        is True
    )
    mock_client.head_object.assert_called_once_with(
        Bucket="jod562-gis-private", Key="tiles/test.mbtiles"
    )

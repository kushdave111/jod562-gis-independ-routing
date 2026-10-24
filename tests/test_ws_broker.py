import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.services.ws_broker import WebSocketBroker


@pytest.mark.asyncio
async def test_websocket_broker_subscribe_and_fan_out():
    """Verify that WebSocketBroker subscribes to Redis once and fans out messages to multiple local sockets."""
    mock_redis = MagicMock()
    mock_pubsub = MagicMock()

    # Create message queue for pubsub.get_message
    messages = [
        {"type": "subscribe"},
        {
            "type": "message",
            "channel": b"fleet:org_test:tracking",
            "data": b'{"event":"ping","lat":22.3,"lng":73.1}',
        },
    ]

    async def mock_get_message(ignore_subscribe_messages=True, timeout=1.0):
        if messages:
            return messages.pop(0)
        # Sleep a bit to prevent busy loop in test
        await asyncio.sleep(0.05)
        return None

    mock_pubsub.get_message = AsyncMock(side_effect=mock_get_message)
    mock_pubsub.subscribe = AsyncMock()
    mock_pubsub.unsubscribe = AsyncMock()
    mock_pubsub.close = AsyncMock()
    mock_redis.pubsub.return_value = mock_pubsub

    broker = WebSocketBroker(mock_redis)

    ws1 = MagicMock()
    ws1.send_text = AsyncMock()
    ws2 = MagicMock()
    ws2.send_text = AsyncMock()

    channel = "fleet:org_test:tracking"

    # Both clients subscribe to the same channel
    await broker.subscribe(channel, ws1)
    await broker.subscribe(channel, ws2)

    # Redis subscribe should only be called ONCE for the channel
    mock_pubsub.subscribe.assert_called_once_with(channel)

    # Allow listener task to process message
    await asyncio.sleep(0.15)

    # Both sockets should receive the exact same payload
    expected_payload = '{"event":"ping","lat":22.3,"lng":73.1}'
    ws1.send_text.assert_called_with(expected_payload)
    ws2.send_text.assert_called_with(expected_payload)

    # Unsubscribe one client: Redis should still be subscribed because ws2 is active
    await broker.unsubscribe(channel, ws1)
    mock_pubsub.unsubscribe.assert_not_called()

    # Unsubscribe second client: Redis channel should now be unsubscribed
    await broker.unsubscribe(channel, ws2)
    mock_pubsub.unsubscribe.assert_called_once_with(channel)

    # Clean shutdown
    await broker.close()
    mock_pubsub.close.assert_called_once()

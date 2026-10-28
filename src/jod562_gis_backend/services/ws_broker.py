import asyncio
import logging
from collections import defaultdict

from fastapi import WebSocket
from redis.asyncio import Redis
from redis.asyncio.client import PubSub

logger = logging.getLogger(__name__)


class WebSocketBroker:
    """Enterprise In-Process Connection Broker & Redis Pub/Sub Multiplexer.

    Eliminates 1:1 Redis pubsub connection allocation per WebSocket,
    multiplexing thousands of local WebSocket connections across a single
    shared Redis Pub/Sub client.
    """

    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self._pubsub: PubSub | None = None
        self._channel_subscribers: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()
        self._listener_task: asyncio.Task[None] | None = None
        self._running = False

    async def _ensure_listener(self) -> None:
        """Start the background Redis pubsub listener task if not running."""
        if self._listener_task is None or self._listener_task.done():
            self._running = True
            if self._pubsub is None:
                self._pubsub = self.redis.pubsub()
            self._listener_task = asyncio.create_task(
                self._listen_loop(), name="ws-broker-redis-listener"
            )

    async def _listen_loop(self) -> None:
        """Single asynchronous event loop reading messages from Redis and fanning out locally."""
        logger.info("Started WebSocketBroker Redis pubsub listener task")
        try:
            while self._running and self._pubsub is not None:
                try:
                    message = await self._pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                    if not message or message.get("type") != "message":
                        continue

                    raw_channel = message.get("channel")
                    channel = (
                        raw_channel.decode("utf-8")
                        if isinstance(raw_channel, bytes)
                        else str(raw_channel)
                    )
                    raw_data = message.get("data")
                    payload = (
                        raw_data.decode("utf-8")
                        if isinstance(raw_data, bytes)
                        else str(raw_data)
                    )

                    async with self._lock:
                        targets = list(self._channel_subscribers.get(channel, set()))

                    if targets:
                        dead_sockets: list[WebSocket] = []
                        for ws in targets:
                            try:
                                await ws.send_text(payload)
                            except Exception:
                                dead_sockets.append(ws)

                        if dead_sockets:
                            async with self._lock:
                                for dead_ws in dead_sockets:
                                    self._channel_subscribers[channel].discard(dead_ws)
                                    if not self._channel_subscribers[channel]:
                                        del self._channel_subscribers[channel]
                                        if self._pubsub:
                                            await self._pubsub.unsubscribe(channel)
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    logger.debug("WebSocketBroker listener transient notice: %s", exc)
                    await asyncio.sleep(0.2)
        finally:
            logger.info("Stopped WebSocketBroker Redis pubsub listener task")

    async def subscribe(self, channel: str, websocket: WebSocket) -> None:
        """Register a local WebSocket to receive broadcast messages from a channel."""
        async with self._lock:
            needs_redis_sub = len(self._channel_subscribers[channel]) == 0
            self._channel_subscribers[channel].add(websocket)
            await self._ensure_listener()
            if needs_redis_sub and self._pubsub is not None:
                await self._pubsub.subscribe(channel)
                logger.debug("Subscribed Redis pubsub to channel: %s", channel)

    async def unsubscribe(self, channel: str, websocket: WebSocket) -> None:
        """Remove a local WebSocket and unsubscribe from Redis if no local listeners remain."""
        async with self._lock:
            if channel in self._channel_subscribers:
                self._channel_subscribers[channel].discard(websocket)
                if not self._channel_subscribers[channel]:
                    del self._channel_subscribers[channel]
                    if self._pubsub is not None:
                        try:
                            await self._pubsub.unsubscribe(channel)
                            logger.debug(
                                "Unsubscribed Redis pubsub from channel: %s", channel
                            )
                        except Exception as exc:
                            logger.debug("Error unsubscribing from Redis: %s", exc)

    async def close(self) -> None:
        """Gracefully shutdown the broker and close pubsub connections."""
        self._running = False
        if self._listener_task and not self._listener_task.done():
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

        async with self._lock:
            self._channel_subscribers.clear()
            if self._pubsub is not None:
                try:
                    await self._pubsub.close()
                except Exception:
                    pass
                self._pubsub = None


_brokers: dict[asyncio.AbstractEventLoop | None, WebSocketBroker] = {}


def get_ws_broker(redis: Redis) -> WebSocketBroker:
    """Return the event-loop-scoped WebSocketBroker singleton."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop not in _brokers or _brokers[loop] is None:
        _brokers[loop] = WebSocketBroker(redis)
    return _brokers[loop]


async def close_ws_broker() -> None:
    """Shutdown all active WebSocketBrokers on lifespan exit."""
    for loop, broker in list(_brokers.items()):
        if broker is not None:
            try:
                await broker.close()
            except Exception:
                pass
    _brokers.clear()


__all__ = ["WebSocketBroker", "close_ws_broker", "get_ws_broker"]

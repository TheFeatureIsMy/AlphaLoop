"""WebSocket endpoint for real-time push notifications.

Supports cross-process fanout via Redis Pub/Sub (``alphaloop:ws:broadcast``) so
broadcasts emitted from the dedicated ``worker`` container (market ticks, trade
sync, paper MTM, alerts) reach browser connections held by ``api`` instances.
When ``REDIS_URL`` is unset (local unit tests / single-process dev without
Redis), broadcasts stay strictly in-memory with zero network overhead.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.security.ws_auth import authenticate_websocket

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

WS_PUBSUB_CHANNEL = "alphaloop:ws:broadcast"


class ConnectionManager:
    """Manages WebSocket connections, tenant context, and cross-process fanout."""

    def __init__(self, redis_url: str | None = None):
        self._connections: dict[WebSocket, set[str]] = {}
        self._tenants: dict[WebSocket, int | None] = {}
        self._lock = asyncio.Lock()
        self._instance_id: str = uuid.uuid4().hex
        self._redis_url_override: str | None = redis_url
        self._redis_pub = None
        self._sub_task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None

    def _effective_redis_url(self) -> str:
        if self._redis_url_override is not None:
            return self._redis_url_override.strip()
        return (settings.redis_url or "").strip()

    async def connect(self, ws: WebSocket, tenant_id: int | None = None):
        await ws.accept()
        async with self._lock:
            self._connections[ws] = set()
            self._tenants[ws] = tenant_id

    async def disconnect(self, ws: WebSocket):
        async with self._lock:
            self._connections.pop(ws, None)
            self._tenants.pop(ws, None)

    async def subscribe(self, ws: WebSocket, channels: list[str]):
        async with self._lock:
            if ws in self._connections:
                self._connections[ws].update(channels)

    async def unsubscribe(self, ws: WebSocket, channels: list[str]):
        async with self._lock:
            if ws in self._connections:
                self._connections[ws] -= set(channels)

    def subscriber_count(self, channel: str) -> int:
        return sum(1 for chs in self._connections.values() if channel in chs)

    async def _deliver_local(
        self, channel: str, data: dict, tenant_id: int | None = None
    ) -> None:
        message = json.dumps({"channel": channel, "data": data})
        async with self._lock:
            targets = [
                ws
                for ws, chs in self._connections.items()
                if channel in chs
                and (tenant_id is None or self._tenants.get(ws) in (None, tenant_id))
            ]
        for ws in targets:
            try:
                await ws.send_text(message)
            except Exception:
                await self.disconnect(ws)

    async def _publish_redis(
        self, channel: str, data: dict, tenant_id: int | None = None
    ) -> None:
        redis_url = self._effective_redis_url()
        if not redis_url:
            return
        try:
            if self._redis_pub is None:
                import redis.asyncio as aioredis

                self._redis_pub = aioredis.from_url(redis_url, decode_responses=True)
            envelope = json.dumps({
                "origin": self._instance_id,
                "channel": channel,
                "data": data,
                "tenant_id": tenant_id,
            })
            await self._redis_pub.publish(WS_PUBSUB_CHANNEL, envelope)
        except Exception as exc:
            logger.debug("WS Redis publish failed (local delivery intact): %s", exc)
            # Reset publisher so next publish reconnects cleanly after a blip.
            pub = self._redis_pub
            self._redis_pub = None
            if pub is not None:
                try:
                    await pub.aclose()
                except Exception:
                    pass

    async def handle_pubsub_payload(self, raw: str | bytes) -> bool:
        """Process a single message received from Redis Pub/Sub.

        Returns True when delivered locally, False when ignored (self-origin or
        malformed payload).
        """
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        if payload.get("origin") == self._instance_id:
            return False
        channel = payload.get("channel")
        data = payload.get("data")
        if not isinstance(channel, str) or not isinstance(data, dict):
            return False
        await self._deliver_local(channel, data, tenant_id=payload.get("tenant_id"))
        return True

    async def _redis_subscriber_loop(self, redis_url: str) -> None:
        import redis.asyncio as aioredis

        backoff = 1.0
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            client = None
            pubsub = None
            try:
                client = aioredis.from_url(redis_url, decode_responses=True)
                pubsub = client.pubsub()
                await pubsub.subscribe(WS_PUBSUB_CHANNEL)
                backoff = 1.0
                logger.info("WS Redis Pub/Sub bridge subscribed to %s", WS_PUBSUB_CHANNEL)
                while not self._stop_event.is_set():
                    msg = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                    if msg and msg.get("type") == "message":
                        await self.handle_pubsub_payload(msg.get("data", ""))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "WS Redis Pub/Sub bridge error (%s); retrying in %.1fs", exc, backoff
                )
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 10.0)
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.unsubscribe(WS_PUBSUB_CHANNEL)
                        await pubsub.aclose()
                    except Exception:
                        pass
                if client is not None:
                    try:
                        await client.aclose()
                    except Exception:
                        pass

    async def start_redis_bridge(self) -> None:
        """Start background Redis Pub/Sub subscriber for cross-process fanout."""
        redis_url = self._effective_redis_url()
        if not redis_url:
            return
        if self._sub_task is not None and not self._sub_task.done():
            return
        self._stop_event = asyncio.Event()
        self._sub_task = asyncio.create_task(
            self._redis_subscriber_loop(redis_url),
            name="ws-redis-pubsub-bridge",
        )

    async def stop_redis_bridge(self) -> None:
        """Stop background subscriber and close any lazy Redis publisher."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._sub_task is not None:
            self._sub_task.cancel()
            try:
                await self._sub_task
            except (asyncio.CancelledError, Exception):
                pass
            self._sub_task = None
        if self._redis_pub is not None:
            try:
                await self._redis_pub.aclose()
            except Exception:
                pass
            self._redis_pub = None

    async def broadcast(self, channel: str, data: dict, tenant_id: int | None = None):
        await self._deliver_local(channel, data, tenant_id=tenant_id)
        await self._publish_redis(channel, data, tenant_id=tenant_id)


manager = ConnectionManager()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    ctx = await authenticate_websocket(ws)
    if ctx is None:
        return
    await manager.connect(ws, tenant_id=ctx["tenant_id"])
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            action = msg.get("action")
            channels = msg.get("channels", [])

            if action == "subscribe" and isinstance(channels, list):
                await manager.subscribe(ws, channels)
                await ws.send_text(json.dumps({"action": "subscribed", "channels": channels}))
                if "market_ticks" in channels:
                    from app.services.providers.realtime.ccxt_ticker_stream import (
                        send_market_tick_snapshot,
                    )

                    await send_market_tick_snapshot(ws)
            elif action == "unsubscribe" and isinstance(channels, list):
                await manager.unsubscribe(ws, channels)
                await ws.send_text(json.dumps({"action": "unsubscribed", "channels": channels}))
            elif action == "ping":
                await ws.send_text(json.dumps({"action": "pong"}))
    except WebSocketDisconnect:
        await manager.disconnect(ws)

"""CCXT Binance whole-market ticker background poller. Updates TickerCache & MarketSnapshotService."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time

logger = logging.getLogger(__name__)


def _optional_number(value) -> float | None:
    """A missing or non-finite figure is unknown, never a measured zero."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _known_number(item: dict, key: str, known_key: str) -> float | None:
    """The figure only when the producer measured it; an unpublished field stays unknown."""
    if item.get(known_key) is False:
        return None
    return _optional_number(item.get(key))


def _cache_entry(item: dict) -> dict:
    """Ticker-cache record that keeps unknown figures unknown.

    Consumers (quote bus, market tape, alert rules, WS snapshot) read these fields directly, so a
    placeholder copied in here would be read as a measurement. A two-sided book the upstream never
    published is stored as None rather than as the ±0.03% band the snapshot row carries for scoring.
    """
    book_known = item.get("spread_bps_known") is not False
    return {
        "last": item["price"],
        "bid": item.get("bid") if book_known else None,
        "ask": item.get("ask") if book_known else None,
        "change_pct": _known_number(item, "change_24h_pct", "change_24h_known"),
        "volume": _known_number(item, "quote_volume_24h", "quote_volume_24h_known"),
        "ts": item["ts"],
    }


def _tick_payload(items: list[dict]) -> dict[str, dict]:
    """Compact per-symbol tick map, dropping anything without a usable positive price."""
    return {
        str(it["symbol"]): {
            "price": float(it.get("price") or 0),
            "change_24h_pct": _known_number(it, "change_24h_pct", "change_24h_known"),
            "volume": _known_number(it, "quote_volume_24h", "quote_volume_24h_known"),
            "market_id": str(it.get("market_id") or "crypto"),
            "ts": int(it.get("ts") or 0),
        }
        for it in items[:160]
        if it.get("symbol") and float(it.get("price") or 0) > 0
    }


def _proxy_from_env() -> str | None:
    """Read an outbound HTTPS proxy from the standard env vars, if set."""
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(key)
        if value:
            return value
    return None


async def broadcast_market_ticks(items: list[dict], *, source_mode: str = "live_exchange") -> None:
    """Broadcast compact latest price snapshots to WebSocket subscribers on `market_ticks`."""
    ticks = _tick_payload(items)
    if not ticks:
        return
    try:
        from app.routers.websocket import manager

        if manager.subscriber_count("market_ticks") <= 0:
            return
        await manager.broadcast(
            "market_ticks",
            {"source_mode": source_mode, "ticks": ticks},
        )
    except Exception as exc:
        logger.debug("WS market_ticks broadcast skipped: %s", exc)


async def send_market_tick_snapshot(ws) -> None:
    """Send the current ticker-cache snapshot to one freshly subscribed socket.

    A new subscriber otherwise waits for the poller's next push, which can be a whole
    poll cycle away while the UI reports "no quote" for a symbol the platform can
    already price. The ticks carry their exchange ``ts``, so a snapshot of a stale
    cache is still judged stale by the client rather than presented as live.
    """
    try:
        from app.services.providers.realtime.ticker_cache import ticker_cache

        ticks = _tick_payload([
            {
                "symbol": symbol,
                "price": entry.get("last"),
                "change_24h_pct": entry.get("change_pct"),
                "quote_volume_24h": entry.get("volume"),
                "ts": entry.get("ts"),
            }
            for symbol, entry in list(ticker_cache.all().items())[:160]
        ])
        if not ticks:
            return
        await ws.send_text(json.dumps({
            "channel": "market_ticks",
            "data": {"source_mode": "cache_snapshot", "ticks": ticks},
        }))
    except Exception as exc:
        logger.debug("WS market_ticks snapshot skipped: %s", exc)


async def run_binance_ticker_stream(symbols: list[str] | None = None) -> None:
    """Background task: poll whole-market Crypto (lightweight REST, zero CCXT RAM spike) & Equity snapshots.

    The poll runs as its own task so the 2.5s tick push never waits on it: a slow or
    failing upstream used to stall the push for the whole fetch, and a stalled push
    ages the cached quotes past the client's 30s freshness window.
    """
    from app.services.equity_market_data import fetch_equity_batch_snapshots, snapshot_source_mode
    from app.services.market_snapshot_service import MarketSnapshotService
    from app.services.providers.realtime.ticker_cache import ticker_cache

    snap_svc = MarketSnapshotService()
    eq_cycle = 0

    async def _poll_once() -> None:
        nonlocal eq_cycle
        crypto_items, used_exchange = await asyncio.to_thread(
            snap_svc._fetch_live_parts,
            market_id="crypto",
            exchange="binance",
            in_pytest=False,
        )
        if symbols and crypto_items:
            sym_set = {s.strip().upper() for s in symbols}
            crypto_items = [it for it in crypto_items if str(it.get("symbol") or "").upper() in sym_set]

        if crypto_items:
            for item in crypto_items:
                ticker_cache.set(item["symbol"], _cache_entry(item))
            if not symbols:
                snap_svc.set_cached_snapshot(
                    crypto_items,
                    market_id="crypto",
                    exchange=used_exchange or "binance",
                    source_mode="live_exchange",
                )
                await broadcast_market_ticks(crypto_items, source_mode="live_exchange")

        # Refresh equity batch snapshots (A-Share / HK / US) every 2nd cycle
        if not symbols and eq_cycle % 2 == 0:
            eq_items = await asyncio.to_thread(fetch_equity_batch_snapshots, None, market_id="all")
            if eq_items:
                for item in eq_items:
                    ticker_cache.set(item["symbol"], _cache_entry(item))
                for eq_mkt in ("a_share", "us_stock", "hk_stock"):
                    sub = [it for it in eq_items if it.get("market_id") == eq_mkt]
                    if sub:
                        snap_svc.set_cached_snapshot(
                            sub,
                            market_id=eq_mkt,
                            exchange="binance",
                            source_mode=snapshot_source_mode(sub),
                        )
                await broadcast_market_ticks(eq_items, source_mode=snapshot_source_mode(eq_items))
                if crypto_items:
                    snap_svc.set_cached_snapshot(
                        crypto_items + eq_items,
                        market_id="all",
                        exchange="binance",
                        source_mode=snapshot_source_mode(crypto_items + eq_items),
                    )
        eq_cycle += 1

    poll: asyncio.Task | None = None
    retry_at = 0.0
    last_poll_started = 0.0
    min_poll_interval = 20.0 if symbols else 5.0
    while True:
        try:
            if poll is not None and poll.done():
                try:
                    poll.result()
                except Exception as exc:
                    logger.warning("Ticker poll error: %s", exc)
                    retry_at = time.monotonic() + 30.0
                poll = None

            now = time.monotonic()
            if poll is None and now >= retry_at and (now - last_poll_started) >= min_poll_interval:
                poll = asyncio.create_task(_poll_once())
                last_poll_started = now

            await asyncio.sleep(2.5)
            if symbols:
                continue
            from app.routers.websocket import manager

            if manager.subscriber_count("market_ticks") > 0:
                cached_items = [
                    {
                        "symbol": k,
                        "price": v.get("last"),
                        "change_24h_pct": v.get("change_pct"),
                        "quote_volume_24h": v.get("volume"),
                        "ts": v.get("ts"),
                    }
                    for k, v in list(ticker_cache.all().items())[:120]
                ]
                await broadcast_market_ticks(cached_items, source_mode="cache_replay")
        except asyncio.CancelledError:
            if poll is not None:
                poll.cancel()
            raise
        except Exception as exc:
            logger.warning("Ticker push error: %s", exc)
            await asyncio.sleep(2.5)

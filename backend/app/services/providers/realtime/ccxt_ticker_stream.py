"""CCXT Binance whole-market ticker background poller. Updates TickerCache & MarketSnapshotService."""
from __future__ import annotations

import asyncio
import logging
import os

logger = logging.getLogger(__name__)


def _proxy_from_env() -> str | None:
    """Read an outbound HTTPS proxy from the standard env vars, if set."""
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(key)
        if value:
            return value
    return None


async def broadcast_market_ticks(items: list[dict], *, source_mode: str = "live_exchange") -> None:
    """Broadcast compact latest price snapshots to WebSocket subscribers on `market_ticks`."""
    if not items:
        return
    try:
        from app.routers.websocket import manager

        if manager.subscriber_count("market_ticks") <= 0:
            return
        ticks = {
            str(it["symbol"]): {
                "price": float(it.get("price") or 0),
                "change_24h_pct": float(it.get("change_24h_pct") or 0),
                "volume": float(it.get("quote_volume_24h") or 0),
                "market_id": str(it.get("market_id") or "crypto"),
                "ts": int(it.get("ts") or 0),
            }
            for it in items[:160]
            if it.get("symbol") and float(it.get("price") or 0) > 0
        }
        if ticks:
            await manager.broadcast(
                "market_ticks",
                {"source_mode": source_mode, "ticks": ticks},
            )
    except Exception as exc:
        logger.debug("WS market_ticks broadcast skipped: %s", exc)


async def run_binance_ticker_stream(symbols: list[str] | None = None) -> None:
    """Background task: poll whole-market Crypto (lightweight REST, zero CCXT RAM spike) & Equity snapshots."""
    from app.services.equity_market_data import fetch_equity_batch_snapshots
    from app.services.market_snapshot_service import MarketSnapshotService
    from app.services.providers.realtime.ticker_cache import ticker_cache

    snap_svc = MarketSnapshotService()
    eq_cycle = 0
    while True:
        try:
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
                    ticker_cache.set(item["symbol"], {
                        "last": item["price"],
                        "bid": item["bid"],
                        "ask": item["ask"],
                        "change_pct": item["change_24h_pct"],
                        "volume": item["quote_volume_24h"],
                        "ts": item["ts"],
                    })
                if not symbols:
                    snap_svc.set_cached_snapshot(
                        crypto_items,
                        market_id="crypto",
                        exchange=used_exchange or "binance",
                        source_mode="live_exchange",
                    )
                    await broadcast_market_ticks(crypto_items, source_mode="live_exchange")

            # Refresh equity batch snapshots (A-Share / HK / US) every 2nd cycle (~20s)
            if not symbols and eq_cycle % 2 == 0:
                eq_items = await asyncio.to_thread(fetch_equity_batch_snapshots, None, market_id="all")
                if eq_items:
                    for item in eq_items:
                        ticker_cache.set(item["symbol"], {
                            "last": item["price"],
                            "bid": item["bid"],
                            "ask": item["ask"],
                            "change_pct": item["change_24h_pct"],
                            "volume": item["quote_volume_24h"],
                            "ts": item["ts"],
                        })
                    for eq_mkt in ("a_share", "us_stock", "hk_stock"):
                        sub = [it for it in eq_items if it.get("market_id") == eq_mkt]
                        if sub:
                            snap_svc.set_cached_snapshot(
                                sub,
                                market_id=eq_mkt,
                                exchange="binance",
                                source_mode="live_exchange",
                            )
                    await broadcast_market_ticks(eq_items, source_mode="live_exchange")
                    if crypto_items:
                        snap_svc.set_cached_snapshot(
                            crypto_items + eq_items,
                            market_id="all",
                            exchange="binance",
                            source_mode="live_exchange",
                        )
            eq_cycle += 1

            # Push cached/fast-tick deltas every ~2.5s while WebSocket subscribers are connected
            if not symbols:
                for _tick_step in range(4):
                    await asyncio.sleep(2.5)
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
                        await broadcast_market_ticks(cached_items, source_mode="live_exchange")
            else:
                await asyncio.sleep(20)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Ticker poll error: %s", exc)
            await asyncio.sleep(30)

"""Shared Market Data Bus — single-flight coalesced multi-asset quote & candle gateway.

Prevents multi-tenant strategies, scanners, and price alerts from storming upstream
exchange/equity REST endpoints by coalescing concurrent identical requests and caching
results briefly in Redis (with automatic in-memory fallback).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


def _finite_or_none(value: Any) -> float | None:
    """A missing or non-finite figure is unknown, never a measured zero."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


class SharedMarketDataBus:
    """Process-local single-flight + optional Redis shared cache for OHLCV and live quotes."""

    def __init__(self) -> None:
        self._mem_cache: dict[str, tuple[float, Any]] = {}
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self._redis = None

    def _get_redis(self):
        if not settings.redis_url:
            return None
        if self._redis is None:
            try:
                import redis

                self._redis = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=1.5)
            except Exception:
                return None
        return self._redis

    def _read_cache(self, key: str) -> Any | None:
        now = time.monotonic()
        hit = self._mem_cache.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        r = self._get_redis()
        if r is not None:
            try:
                raw = r.get(key)
                if raw:
                    val = json.loads(raw)
                    self._mem_cache[key] = (now + 5.0, val)
                    return val
            except Exception:
                pass
        return None

    def _write_cache(self, key: str, value: Any, ttl_s: float) -> None:
        self._mem_cache[key] = (time.monotonic() + ttl_s, value)
        # Keep memory bounded
        if len(self._mem_cache) > 800:
            now = time.monotonic()
            expired = [k for k, (exp, _) in self._mem_cache.items() if exp <= now]
            for k in expired[:400]:
                self._mem_cache.pop(k, None)
        r = self._get_redis()
        if r is not None:
            try:
                r.setex(key, max(2, int(ttl_s)), json.dumps(value, default=str))
            except Exception:
                pass

    async def get_candles(
        self,
        symbol: str,
        timeframe: str = "1h",
        limit: int = 120,
        *,
        ttl_s: float = 20.0,
        exchange: str = "binance",
    ) -> list[dict[str, Any]]:
        """Fetch multi-market OHLCV candles with single-flight coalescing."""
        clean_sym = symbol.strip().upper()
        tf = (timeframe or "1h").strip()
        ex_low = (exchange or "binance").strip().lower()
        cache_key = (
            f"alphaloop:mdb:candles:{ex_low}:{clean_sym}:{tf}:{limit}"
            if ex_low != "binance"
            else f"alphaloop:mdb:candles:{clean_sym}:{tf}:{limit}"
        )
        cached = self._read_cache(cache_key)
        if isinstance(cached, list) and cached:
            return cached

        existing_fut = self._inflight.get(cache_key)
        if existing_fut is not None:
            return await existing_fut

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[list[dict[str, Any]]] = loop.create_future()
        self._inflight[cache_key] = fut
        try:
            from app.services.research.report_builder import fetch_public_klines

            rows = await fetch_public_klines(clean_sym, tf, limit=limit, exchange=ex_low)
            normalized: list[dict[str, Any]] = []
            for r in (rows or [])[-limit:]:
                if isinstance(r, dict):
                    normalized.append(
                        {
                            "timestamp": r.get("timestamp") or r.get("time") or r.get("date"),
                            "open": float(r.get("open", 0)),
                            "high": float(r.get("high", 0)),
                            "low": float(r.get("low", 0)),
                            "close": float(r.get("close", 0)),
                            "volume": float(r.get("volume", 0)),
                        }
                    )
                elif isinstance(r, (list, tuple)) and len(r) >= 6:
                    normalized.append(
                        {
                            "timestamp": r[0],
                            "open": float(r[1]),
                            "high": float(r[2]),
                            "low": float(r[3]),
                            "close": float(r[4]),
                            "volume": float(r[5]),
                        }
                    )
            if normalized:
                self._write_cache(cache_key, normalized, ttl_s=ttl_s)
            if not fut.done():
                fut.set_result(normalized)
            return normalized
        except Exception as exc:
            logger.debug("MarketDataBus get_candles(%s, %s) failed: %s", clean_sym, tf, exc)
            if not fut.done():
                fut.set_result([])
            return []
        finally:
            self._inflight.pop(cache_key, None)

    async def get_quote(self, symbol: str) -> dict[str, Any] | None:
        """Return latest quote {symbol, price, change_pct_24h, rsi_14} using ticker cache or candles.

        ``change_pct_24h`` is ``None`` when the source carries no 24h statistic; an absent
        figure is never reported as a measured ``0.0``, because a change-threshold alert
        would then fire on a fabricated observation.
        """
        clean_sym = symbol.strip().upper()
        cache_key = f"alphaloop:mdb:quote:{clean_sym}"
        cached = self._read_cache(cache_key)
        if isinstance(cached, dict) and float(cached.get("price") or 0) > 0:
            return cached

        # 1. Fast path: in-memory realtime ticker cache (crypto WS)
        try:
            from app.services.providers.realtime.ticker_cache import ticker_cache

            tk = ticker_cache.get(clean_sym)
            if isinstance(tk, dict) and float(tk.get("last") or 0) > 0:
                raw_change = tk.get("percentage")
                if raw_change is None:
                    raw_change = tk.get("change_pct")
                quote = {
                    "symbol": clean_sym,
                    "price": float(tk["last"]),
                    "change_pct_24h": _finite_or_none(raw_change),
                    "rsi_14": None,
                    "source": "ticker_cache",
                }
                self._write_cache(cache_key, quote, ttl_s=4.0)
                return quote
        except Exception:
            pass

        # 2. Multi-asset candle fallback (works for US/HK/A-share/Crypto)
        candles = await self.get_candles(clean_sym, "1d", limit=30, ttl_s=25.0)
        if not candles:
            return None
        closes = [float(c["close"]) for c in candles if float(c.get("close", 0)) > 0]
        if not closes:
            return None
        last = closes[-1]
        # A single bar is not a 24h change: there is no previous close to compare against.
        chg_pct = (
            round((last - closes[-2]) / closes[-2] * 100.0, 3)
            if len(closes) >= 2 and closes[-2] > 0
            else None
        )
        rsi_val = _quick_rsi_14(closes)
        quote = {
            "symbol": clean_sym,
            "price": last,
            "change_pct_24h": chg_pct,
            "rsi_14": round(rsi_val, 2) if rsi_val is not None else None,
            "source": "candles_1d",
        }
        self._write_cache(cache_key, quote, ttl_s=15.0)
        return quote


def _quick_rsi_14(closes: list[float]) -> float | None:
    if len(closes) < 15:
        return None
    gains = []
    losses = []
    for i in range(len(closes) - 14, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains) / 14.0
    avg_loss = sum(losses) / 14.0
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


market_data_bus = SharedMarketDataBus()

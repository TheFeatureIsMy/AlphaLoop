"""Market data service using CCXT for real-time data from Binance public API.

No API key required. Uses SQLite cache to avoid rate limits on repeated requests.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from app.services.system_trust import client_ssl_context

_SQLITE_WRITE_LOCK = threading.Lock()
_EXCHANGE_INIT_LOCK = threading.Lock()

# How recently the upstream must have served the bars a caller prices something live from.
LIVE_QUOTE_MAX_STALE_S = 300.0

_BINANCE_REST_MIRRORS = (
    "https://api.binance.com",
    "https://data-api.binance.vision",
)
_OKX_BAR_MAP = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1H",
    "2h": "2H",
    "4h": "4H",
    "6h": "6H",
    "12h": "12H",
    "1d": "1Dutc",
    "1w": "1Wutc",
}
_CRYPTO_QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "FDUSD", "TUSD", "BTC", "ETH", "USD")


def canonical_crypto_pair(symbol: str) -> tuple[str, str] | None:
    """Split a crypto symbol in any venue shape into ``(base, quote)``.

    Accepts ccxt pairs (BTC/USDT, BTC/USDT:USDT), OKX instIds (BTC-USDT-SWAP),
    perp shorthand (BTC-PERP), delivery contracts (BTCUSDT_240329) and bare
    concatenations (BTCUSDT).  Returns ``None`` when no quote asset can be
    identified, so callers refuse the request instead of guessing a pair.
    """
    s = (symbol or "").strip().upper()
    if not s:
        return None
    s = s.split(":", 1)[0]
    if "/" in s:
        base, _, quote = s.partition("/")
        return (base, quote) if base and quote else None
    if "-" in s:
        parts = [p for p in s.split("-") if p]
        if parts and parts[-1] in ("SWAP", "PERP", "FUTURES"):
            parts = parts[:-1]
            if len(parts) == 1:
                return parts[0], "USDT"
        if len(parts) == 2:
            return parts[0], parts[1]
        return None
    if "_" in s:
        head, _, tail = s.partition("_")
        if tail in ("PERP", "SWAP"):
            return head, "USDT"
        s = head
    for quote in _CRYPTO_QUOTE_SUFFIXES:
        if s.endswith(quote) and len(s) > len(quote):
            return s[: -len(quote)], quote
    return None


class MarketDataService:
    """Real-time + cached market data from Binance/OKX public REST APIs."""

    def __init__(self, db_path: str = "data/market_data.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._exchange = None
        self._exchanges: dict[str, Any] = {}
        self._init_db()

    def _get_exchange(self, exchange_id: str = "binance"):
        with _EXCHANGE_INIT_LOCK:
            if exchange_id == "binance" and self._exchange is not None:
                return self._exchange
            if exchange_id in self._exchanges:
                return self._exchanges[exchange_id]
            try:
                import ccxt
                cls = getattr(ccxt, exchange_id, None)
                if cls is None:
                    return None
                ex = cls({"enableRateLimit": True, "timeout": 6000})
                self._exchanges[exchange_id] = ex
                if exchange_id == "binance":
                    self._exchange = ex
                return ex
            except ImportError:
                return None

    @staticmethod
    def _fetch_crypto_rest_ohlcv_sync(symbol: str, timeframe: str, limit: int) -> list:
        """Lightweight direct REST OHLCV fetcher (zero CCXT import / load_markets RAM overhead)."""
        pair = canonical_crypto_pair(symbol)
        if pair is None:
            return []
        base, quote = pair
        binance_sym = f"{base}{quote}"
        okx_sym = f"{base}-{quote}"
        capped_limit = max(10, min(int(limit or 100), 500))
        ctx = client_ssl_context()
        headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}

        # 1. Binance Futures (perp-first) then Binance Spot klines (fast, ~0.1s, <1 MiB RAM)
        for endpoint in (
            "https://fapi.binance.com/fapi/v1/klines",
            *(f"{host}/api/v3/klines" for host in _BINANCE_REST_MIRRORS),
        ):
            url = (
                f"{endpoint}?"
                + urllib.parse.urlencode(
                    {"symbol": binance_sym, "interval": timeframe, "limit": capped_limit}
                )
            )
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                    if getattr(resp, "status", 200) != 200:
                        continue
                    data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, list) and len(data) >= 2:
                    return [
                        [
                            int(c[0]),
                            float(c[1]),
                            float(c[2]),
                            float(c[3]),
                            float(c[4]),
                            float(c[5]),
                        ]
                        for c in data
                        if isinstance(c, list) and len(c) >= 6
                    ]
            except Exception:
                continue

        # 2. OKX public market candles fallback (SWAP perp first, then Spot; newest-first, max 300/page)
        okx_bar = _OKX_BAR_MAP.get(timeframe)
        if okx_bar is None:
            # An unmapped bar size must not borrow daily bars: a 2h chart drawn from 1D
            # candles is a wrong chart, not a coarser one.
            return []
        for okx_inst in (f"{okx_sym}-SWAP", okx_sym):
            okx_url = (
                "https://www.okx.com/api/v5/market/candles?"
                + urllib.parse.urlencode(
                    {"instId": okx_inst, "bar": okx_bar, "limit": min(capped_limit, 300)}
                )
            )
            try:
                req = urllib.request.Request(okx_url, headers=headers)
                with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                    if getattr(resp, "status", 200) == 200:
                        payload = json.loads(resp.read().decode("utf-8"))
                        rows = payload.get("data") if isinstance(payload, dict) else None
                        if isinstance(rows, list) and len(rows) >= 2:
                            parsed = [
                                [
                                    int(c[0]),
                                    float(c[1]),
                                    float(c[2]),
                                    float(c[3]),
                                    float(c[4]),
                                    float(c[5]),
                                ]
                                for c in reversed(rows)
                                if isinstance(c, list) and len(c) >= 6
                            ]
                            if parsed:
                                return parsed
            except Exception:
                continue

        return []

    def _fetch_ccxt_ohlcv_sync(self, symbol: str, timeframe: str, limit: int) -> list:
        # Always prefer lightweight public REST to avoid ~200 MiB CCXT load_markets() RAM spikes
        rest_rows = self._fetch_crypto_rest_ohlcv_sync(symbol, timeframe, limit)
        if rest_rows:
            return rest_rows
        for ex_id in ("binance", "okx", "bitget"):
            ex = self._get_exchange(ex_id)
            if ex is None:
                continue
            try:
                raw = ex.fetch_ohlcv(symbol, timeframe, None, limit)
                if raw:
                    return raw
            except Exception:
                continue
        return []

    def get_ohlcv_sync(
        self,
        symbol: str,
        timeframe: str = "1d",
        limit: int = 100,
        *,
        max_stale_s: float | None = None,
    ) -> list[dict[str, Any]]:
        """Synchronously fetch real OHLCV across Equity (Eastmoney/Tencent) and Crypto (CCXT)."""
        import os
        from app.services.equity_market_data import (
            effective_equity_timeframe,
            fetch_equity_klines,
            is_equity_symbol,
        )

        if is_equity_symbol(symbol) and effective_equity_timeframe(timeframe) is None:
            # No equity upstream serves this bar size, so a cached row under this key
            # could only hold another timeframe's bars.
            return []

        cached = self._get_cached_ohlcv(symbol, timeframe, limit)
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return cached or []

        if cached and len(cached) >= limit and self._is_cache_fresh(symbol, timeframe):
            return cached

        if is_equity_symbol(symbol):
            bars = fetch_equity_klines(symbol, timeframe=timeframe, limit=limit)
            if bars:
                raw_rows = [
                    [b["timestamp"], b["open"], b["high"], b["low"], b["close"], b["volume"]]
                    for b in bars
                ]
                self._cache_ohlcv(symbol, timeframe, raw_rows)
                return bars[-limit:]
            return self._stale_fallback(symbol, timeframe, cached, max_stale_s)

        raw = self._fetch_ccxt_ohlcv_sync(symbol, timeframe, limit)
        if raw:
            self._cache_ohlcv(symbol, timeframe, raw)
            return [
                {
                    "timestamp": candle[0],
                    "open": float(candle[1]),
                    "high": float(candle[2]),
                    "low": float(candle[3]),
                    "close": float(candle[4]),
                    "volume": float(candle[5]),
                }
                for candle in raw
            ]
        return self._stale_fallback(symbol, timeframe, cached, max_stale_s)

    def _init_db(self) -> None:
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ohlcv_cache (
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    timestamp INTEGER NOT NULL,
                    open REAL,
                    high REAL,
                    low REAL,
                    close REAL,
                    volume REAL,
                    fetched_at TEXT NOT NULL,
                    PRIMARY KEY (symbol, timeframe, timestamp)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol_tf
                ON ohlcv_cache(symbol, timeframe, timestamp)
            """)
            conn.commit()

    @property
    def available(self) -> bool:
        try:
            import ccxt  # noqa: F401
            return True
        except ImportError:
            return False

    async def get_recent_prices(self, symbol: str, limit: int = 100) -> list[float]:
        """Get recent close prices. Try cache first, then fetch from exchange/equity feed."""
        import asyncio

        bars = await asyncio.to_thread(self.get_ohlcv_sync, symbol, "1h", limit)
        return [float(b["close"]) for b in bars] if bars else []

    async def get_ohlcv(
        self,
        symbol: str,
        timeframe: str = "1d",
        limit: int = 100,
        *,
        max_stale_s: float | None = None,
    ) -> list[dict[str, Any]]:
        """Get full OHLCV data. Returns list of dicts with open/high/low/close/volume."""
        import asyncio

        return await asyncio.to_thread(
            self.get_ohlcv_sync, symbol, timeframe, limit, max_stale_s=max_stale_s
        )

    def _get_cached_prices(self, symbol: str, timeframe: str, limit: int) -> list[float]:
        with sqlite3.connect(str(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT close FROM ohlcv_cache WHERE symbol=? AND timeframe=? ORDER BY timestamp DESC LIMIT ?",
                (symbol, timeframe, limit),
            ).fetchall()
        return [float(r[0]) for r in reversed(rows)] if rows else []

    def _cache_age_s(self, symbol: str, timeframe: str) -> float | None:
        """Seconds since the newest cached row was fetched; None when nothing is cached."""
        try:
            with sqlite3.connect(str(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT MAX(fetched_at) FROM ohlcv_cache WHERE symbol=? AND timeframe=?",
                    (symbol, timeframe),
                ).fetchone()
            if not row or not row[0]:
                return None
            fetched = datetime.fromisoformat(str(row[0]))
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - fetched).total_seconds()
        except Exception:
            return None

    def _is_cache_fresh(self, symbol: str, timeframe: str) -> bool:
        """Prevent indefinite stale SQLite cache hits on live mark-to-market & scanner calls."""
        ttl_s = 60.0 if timeframe in ("1m", "3m", "5m", "15m", "30m", "1h") else 300.0
        age_s = self._cache_age_s(symbol, timeframe)
        return age_s is not None and 0.0 <= age_s <= ttl_s

    def _stale_fallback(
        self,
        symbol: str,
        timeframe: str,
        cached: list[dict[str, Any]],
        max_stale_s: float | None,
    ) -> list[dict[str, Any]]:
        """Cached bars standing in for a fetch that just failed.

        A caller that prices something live passes `max_stale_s`: without a bound, a failed fetch
        hands it a bar from days ago as if it were the current quote.
        """
        if not cached or max_stale_s is None:
            return cached or []
        age_s = self._cache_age_s(symbol, timeframe)
        return cached if age_s is not None and 0.0 <= age_s <= max_stale_s else []

    def _get_cached_ohlcv(self, symbol: str, timeframe: str, limit: int) -> list[dict]:
        with sqlite3.connect(str(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT timestamp, open, high, low, close, volume FROM ohlcv_cache WHERE symbol=? AND timeframe=? ORDER BY timestamp DESC LIMIT ?",
                (symbol, timeframe, limit),
            ).fetchall()
        if not rows:
            return []
        return [
            {"timestamp": r[0], "open": float(r[1]), "high": float(r[2]),
             "low": float(r[3]), "close": float(r[4]), "volume": float(r[5])}
            for r in reversed(rows)
        ]

    def _cache_ohlcv(self, symbol: str, timeframe: str, ohlcv: list) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with _SQLITE_WRITE_LOCK, sqlite3.connect(str(self.db_path), timeout=10.0) as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO ohlcv_cache (symbol, timeframe, timestamp, open, high, low, close, volume, fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
                [(symbol, timeframe, c[0], c[1], c[2], c[3], c[4], c[5], now) for c in ohlcv],
            )
            conn.commit()


# Module-level singleton
market_data_service = MarketDataService()

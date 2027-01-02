"""In-memory cache of latest ticker prices per symbol."""
from __future__ import annotations

import time
from typing import Any


class TickerCache:
    """Singleton. set/get latest ticker per symbol; entries expire after ttl_s."""

    def __init__(self, ttl_s: float = 60.0) -> None:
        self._data: dict[str, tuple[float, dict[str, Any]]] = {}
        self.ttl_s = ttl_s

    def set(self, symbol: str, ticker: dict[str, Any]) -> None:
        self._data[symbol] = (time.time(), ticker)

    def set_price(self, symbol: str, price: float, ts: int | None = None) -> None:
        """Record a bare price without destroying a fuller cached quote.

        A partial record must never replace a whole-market record: consumers read
        ``change_pct`` / ``volume`` / ``bid`` / ``ask`` from the cached entry, so
        overwriting one with ``{"last", "ts"}`` turned a known 24h change and turnover
        into a fabricated zero. An entry that already carries a usable price belongs to
        the poller that published it and is left alone.
        """
        px = float(price or 0)
        if px <= 0:
            return
        existing = self.get(symbol)
        if isinstance(existing, dict) and float(existing.get("last") or 0) > 0:
            return
        self._data[symbol] = (time.time(), {"last": px, "ts": int(ts or time.time() * 1000)})

    def get(self, symbol: str) -> dict[str, Any] | None:
        if symbol not in self._data:
            return None
        ts, ticker = self._data[symbol]
        if time.time() - ts > self.ttl_s:
            del self._data[symbol]
            return None
        return ticker

    def all(self) -> dict[str, dict[str, Any]]:
        return {sym: t for sym, (ts, t) in self._data.items() if time.time() - ts <= self.ttl_s}

    def feed_state(
        self,
        stale_after_s: float = 30.0,
        now: float | None = None,
    ) -> tuple[str, float | None]:
        """Classify the realtime quote feed as ``live`` / ``stale`` / ``unavailable``.

        Returns the state and the age in seconds of the newest cached quote, so a
        caller can show how old the freshest price is instead of asserting that
        quotes are live while the poller is down.  ``stale_after_s`` is the age
        past which a quote is still cached but must no longer be called live.
        """
        now = time.time() if now is None else now
        ages = [now - ts for ts, _ in self._data.values() if now - ts <= self.ttl_s]
        if not ages:
            return "unavailable", None
        newest = max(0.0, min(ages))
        return ("live" if newest <= stale_after_s else "stale"), newest


# Process-wide singleton
ticker_cache = TickerCache()

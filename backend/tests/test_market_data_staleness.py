"""A cached bar may only stand in for a failed fetch while it is still recent enough.

Before: both failure paths in `get_ohlcv_sync` returned whatever the SQLite cache held, with no age
bound, so a live-price caller (`paper_signal_service._fetch_live_price`,
`order_ticket_notifier._resolve_live_price`) could open a position at a quote from days ago.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from app.services.manipulation.data_adapter import LiveMarketDataAdapter
from app.services.market_data import LIVE_QUOTE_MAX_STALE_S, MarketDataService

_ROWS = [
    [1_700_000_000_000, 100.0, 101.0, 99.0, 100.5, 10.0],
    [1_700_000_900_000, 100.5, 102.0, 100.0, 101.5, 12.0],
]


def _seeded_service(tmp_path, *, age_s: float, symbol: str = "BTC/USDT", timeframe: str = "15m") -> MarketDataService:
    svc = MarketDataService(db_path=str(tmp_path / "market_data.db"))
    svc._cache_ohlcv(symbol, timeframe, _ROWS)
    fetched = (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat()
    with sqlite3.connect(str(svc.db_path)) as conn:
        conn.execute("UPDATE ohlcv_cache SET fetched_at=?", (fetched,))
        conn.commit()
    return svc


def _offline_service(svc: MarketDataService, monkeypatch) -> MarketDataService:
    # The pytest short-circuit returns the cache before any fetch; the fallback under test is the
    # path taken when the upstream answers with nothing.
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(svc, "_fetch_ccxt_ohlcv_sync", lambda *a, **k: [])
    return svc


def test_ancient_cache_is_not_handed_to_a_live_price_caller(tmp_path, monkeypatch):
    svc = _offline_service(_seeded_service(tmp_path, age_s=3 * 24 * 3600), monkeypatch)
    assert svc.get_ohlcv_sync("BTC/USDT", "15m", limit=2, max_stale_s=LIVE_QUOTE_MAX_STALE_S) == []


def test_recent_cache_still_answers_a_live_price_caller(tmp_path, monkeypatch):
    svc = _offline_service(_seeded_service(tmp_path, age_s=30.0), monkeypatch)
    bars = svc.get_ohlcv_sync("BTC/USDT", "15m", limit=2, max_stale_s=LIVE_QUOTE_MAX_STALE_S)
    assert [b["close"] for b in bars] == [100.5, 101.5]


def test_historical_callers_keep_the_unbounded_fallback(tmp_path, monkeypatch):
    # Backtests legitimately read cached history; only callers that price something live opt in.
    svc = _offline_service(_seeded_service(tmp_path, age_s=3 * 24 * 3600), monkeypatch)
    bars = svc.get_ohlcv_sync("BTC/USDT", "15m", limit=2)
    assert [b["close"] for b in bars] == [100.5, 101.5]


def test_equity_fallback_is_bounded_too(tmp_path, monkeypatch):
    from app.services import equity_market_data as emd

    svc = _seeded_service(tmp_path, age_s=3 * 24 * 3600, symbol="600519.SH", timeframe="1d")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(emd, "fetch_equity_klines", lambda *a, **k: [])

    assert svc.get_ohlcv_sync("600519.SH", "1d", limit=2, max_stale_s=LIVE_QUOTE_MAX_STALE_S) == []
    assert len(svc.get_ohlcv_sync("600519.SH", "1d", limit=2)) == 2


def test_live_adapter_forwards_the_staleness_bound():
    captured: dict = {}

    class _Market:
        available = True

        async def get_ohlcv(self, symbol, timeframe="1d", limit=100, *, max_stale_s=None):
            captured.update(
                symbol=symbol, timeframe=timeframe, limit=limit, max_stale_s=max_stale_s
            )
            return [{"close": 1.0}]

    bars = LiveMarketDataAdapter(market_service=_Market()).get_ohlcv(
        "BTC/USDT", "15m", limit=2, max_stale_s=LIVE_QUOTE_MAX_STALE_S
    )
    assert bars == [{"close": 1.0}]
    assert captured["max_stale_s"] == LIVE_QUOTE_MAX_STALE_S


def _stub_adapter(monkeypatch, seen: dict) -> None:
    """A cold ticker cache plus an adapter that records the staleness bound it was asked for."""
    import app.services.manipulation.data_adapter as da
    from app.services.providers.realtime.ticker_cache import ticker_cache

    class _Adapter:
        def get_ohlcv(self, symbol, timeframe, limit=100, *, max_stale_s=None):
            seen["max_stale_s"] = max_stale_s
            raise RuntimeError(f"no OHLCV data for {symbol} {timeframe}")

    monkeypatch.setattr(da, "LiveMarketDataAdapter", _Adapter)
    monkeypatch.setattr(ticker_cache, "get", lambda symbol: None)


def test_paper_entry_price_asks_for_a_bounded_fallback(monkeypatch):
    from app.services.paper_signal_service import PaperSignalService

    seen: dict = {}
    _stub_adapter(monkeypatch, seen)

    assert PaperSignalService(db=None)._fetch_live_price("BTC/USDT") is None
    assert seen["max_stale_s"] == LIVE_QUOTE_MAX_STALE_S


def test_order_ticket_price_asks_for_a_bounded_fallback(monkeypatch):
    from app.services.order_ticket_notifier import _resolve_live_price

    seen: dict = {}
    _stub_adapter(monkeypatch, seen)

    assert _resolve_live_price("BTC/USDT") == 0.0
    assert seen["max_stale_s"] == LIVE_QUOTE_MAX_STALE_S

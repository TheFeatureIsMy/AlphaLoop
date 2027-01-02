"""The quote feed must be reported from the ticker cache, never inferred from the
trading-channel configuration.

Before: the status payload carried only `exchange_state` (persisted provider
health), so a terminal streaming live quotes while no execution provider was
configured rendered "market data: standby / simulated".
"""
from __future__ import annotations

import time

from app.services.providers.realtime.ticker_cache import TickerCache


def test_empty_cache_is_unavailable():
    assert TickerCache().feed_state() == ("unavailable", None)


def test_fresh_quote_is_live_and_reports_its_age():
    cache = TickerCache()
    cache.set("BTC/USDT", {"last": 100.0})
    state, age = cache.feed_state(now=time.time() + 4.0)
    assert state == "live"
    assert 4.0 <= age < 4.2


def test_quote_past_the_stale_threshold_is_not_called_live():
    cache = TickerCache()
    cache.set("BTC/USDT", {"last": 100.0})
    state, age = cache.feed_state(now=time.time() + 45.0)
    assert state == "stale"
    assert 45.0 <= age < 45.2


def test_expired_quote_is_unavailable():
    cache = TickerCache(ttl_s=60.0)
    cache.set("BTC/USDT", {"last": 100.0})
    assert cache.feed_state(now=time.time() + 61.0) == ("unavailable", None)


def test_newest_quote_decides_the_state():
    cache = TickerCache()
    cache.set("OLD/USDT", {"last": 1.0})
    cache.set("NEW/USDT", {"last": 2.0})
    state, age = cache.feed_state(now=time.time() + 2.0)
    assert state == "live"
    assert age < 2.2


def test_global_status_publishes_the_quote_feed_state(client):
    from app.services.providers.realtime.ticker_cache import ticker_cache

    ticker_cache.set("BTC/USDT", {"last": 100.0})
    try:
        body = client.get("/api/overview/global-status").json()
        assert body["market_data_state"] == "live"
        assert body["market_data_age_s"] is not None
    finally:
        ticker_cache._data.pop("BTC/USDT", None)


def test_global_status_reports_no_feed_when_the_cache_is_empty(client):
    from app.services.providers.realtime.ticker_cache import ticker_cache

    saved = dict(ticker_cache._data)
    ticker_cache._data.clear()
    try:
        body = client.get("/api/overview/global-status").json()
        assert body["market_data_state"] == "unavailable"
        assert body["market_data_age_s"] is None
    finally:
        ticker_cache._data.update(saved)

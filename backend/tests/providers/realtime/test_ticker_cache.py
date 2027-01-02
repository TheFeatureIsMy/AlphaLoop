"""Tests for TickerCache."""
import time

from app.services.providers.realtime.ticker_cache import TickerCache


def test_set_and_get():
    c = TickerCache(ttl_s=10.0)
    c.set("BTC/USDT", {"last": 50000.0})
    assert c.get("BTC/USDT") == {"last": 50000.0}


def test_get_missing():
    c = TickerCache()
    assert c.get("NOPE") is None


def test_expiry():
    c = TickerCache(ttl_s=0.01)
    c.set("BTC/USDT", {"last": 1.0})
    time.sleep(0.02)
    assert c.get("BTC/USDT") is None


def test_all_filters_expired():
    c = TickerCache(ttl_s=0.01)
    c.set("A", {"v": 1})
    c.set("B", {"v": 2})
    time.sleep(0.02)
    c.set("C", {"v": 3})
    assert "A" not in c.all()
    assert "B" not in c.all()
    assert "C" in c.all()


def test_set_price_never_clobbers_a_whole_market_record():
    """A bare price must not destroy the 24h change / volume a consumer reads.

    The paper mark-to-market pass cached ``{"last", "ts"}`` over the poller's full
    record, so the trade page rendered a fabricated ``0.00%`` 24h change and ``$0``
    turnover for a symbol the platform had real figures for.
    """
    c = TickerCache(ttl_s=60.0)
    c.set("BTC/USDT", {
        "last": 50000.0, "bid": 49999.0, "ask": 50001.0,
        "change_pct": -4.2, "volume": 1.2e10, "ts": 1733000000000,
    })

    c.set_price("BTC/USDT", 50123.0, ts=1733000005000)

    rec = c.get("BTC/USDT")
    assert rec["last"] == 50000.0
    assert rec["change_pct"] == -4.2
    assert rec["volume"] == 1.2e10
    assert rec["bid"] == 49999.0
    assert rec["ts"] == 1733000000000


def test_set_price_fills_a_symbol_the_poller_does_not_cover():
    c = TickerCache(ttl_s=60.0)
    c.set_price("XYZ/USDT", 1.25, ts=1733000000000)
    assert c.get("XYZ/USDT") == {"last": 1.25, "ts": 1733000000000}

    # A non-positive price is not a quote.
    c.set_price("BAD/USDT", 0.0)
    assert c.get("BAD/USDT") is None


def test_set_price_replaces_an_unusable_record():
    c = TickerCache(ttl_s=60.0)
    c.set("BTC/USDT", {"last": 0.0, "change_pct": -4.2})
    c.set_price("BTC/USDT", 50123.0, ts=1733000005000)
    assert c.get("BTC/USDT") == {"last": 50123.0, "ts": 1733000005000}

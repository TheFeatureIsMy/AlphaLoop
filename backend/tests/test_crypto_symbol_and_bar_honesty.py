"""A crypto chart must be drawn from the pair and the bar size that were asked for.

Before: `_fetch_crypto_rest_ohlcv_sync` split only on "/" or "-", so OKX instIds
(BTC-USDT-SWAP), perp shorthand (BTC-PERP), delivery contracts (BTCUSDT_240329) and
bare concatenations (BTCUSDT) produced symbols no venue lists; an unmapped timeframe
also borrowed OKX daily candles, drawing e.g. a 7h chart from 1D bars.
"""
from __future__ import annotations

import urllib.request

from app.routers import trace as trace_router
from app.services.market_data import MarketDataService, canonical_crypto_pair


def test_canonical_pair_covers_every_venue_shape() -> None:
    assert canonical_crypto_pair("BTC/USDT") == ("BTC", "USDT")
    assert canonical_crypto_pair("BTC/USDT:USDT") == ("BTC", "USDT")
    assert canonical_crypto_pair("BTC-USDT-SWAP") == ("BTC", "USDT")
    assert canonical_crypto_pair("ETH-USD-SWAP") == ("ETH", "USD")
    assert canonical_crypto_pair("BTC-PERP") == ("BTC", "USDT")
    assert canonical_crypto_pair("BTC_PERP") == ("BTC", "USDT")
    assert canonical_crypto_pair("BTCUSDT_240329") == ("BTC", "USDT")
    assert canonical_crypto_pair("BTCUSDT") == ("BTC", "USDT")
    assert canonical_crypto_pair("ETHBTC") == ("ETH", "BTC")
    assert canonical_crypto_pair("BTCFDUSD") == ("BTC", "FDUSD")
    assert canonical_crypto_pair("USDT") is None
    assert canonical_crypto_pair("") is None


def test_unidentifiable_pair_is_refused_without_a_request(monkeypatch) -> None:
    calls: list[str] = []

    def fake_urlopen(req, *args, **kwargs):
        calls.append(getattr(req, "full_url", str(req)))
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert MarketDataService._fetch_crypto_rest_ohlcv_sync("???", "1h", 10) == []
    assert calls == []


def test_unmapped_bar_size_never_borrows_daily_candles(monkeypatch) -> None:
    seen: list[str] = []

    def fake_urlopen(req, *args, **kwargs):
        seen.append(getattr(req, "full_url", str(req)))
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert MarketDataService._fetch_crypto_rest_ohlcv_sync("BTC/USDT", "7h", 10) == []
    assert not any("okx.com" in url for url in seen)


def test_bitget_symbol_uses_the_shared_canonicalizer() -> None:
    assert trace_router._bitget_symbol("BTC-USDT-SWAP") == "BTCUSDT"
    assert trace_router._bitget_symbol("BTC/USDT") == "BTCUSDT"
    assert trace_router._bitget_symbol("ETHBTC") == "ETHBTC"
    assert trace_router._bitget_symbol("BTC-PERP") == "BTCUSDT"

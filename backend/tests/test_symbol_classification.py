"""A crypto instrument must never be routed to the equity feed.

Before: `is_equity_symbol` only recognised "/" pairs and USDT/USDC/BUSD suffixes, so
OKX instIds (BTC-USDT-SWAP), perp shorthand (BTC-PERP), delivery contracts
(BTCUSDT_240329) and FDUSD/TUSD pairs were classified as US stocks; the equity
upstream then answered "unavailable" for instruments that do have live data.
"""
from __future__ import annotations

import pytest

from app.services.equity_market_data import is_equity_symbol
from app.services.order_ticket_notifier import normalize_market_id


@pytest.mark.parametrize(
    "symbol",
    [
        "BTC-USDT-SWAP",
        "ETH-USD-SWAP",
        "BTC-PERP",
        "BTC_PERP",
        "BTCUSDT_240329",
        "BTCFDUSD",
        "BTCTUSD",
        "BTC-USD",
        "BTC/USDT:USDT",
        "BTC/USDT",
    ],
)
def test_crypto_venue_shapes_are_not_equities(symbol: str) -> None:
    assert is_equity_symbol(symbol) is False


@pytest.mark.parametrize(
    "symbol",
    ["600519.SH", "300750.SZ", "00700.HK", "0700.HK", "600519", "NVDA", "AAPL", "BRK.B", "SPY"],
)
def test_equity_tickers_stay_equities(symbol: str) -> None:
    assert is_equity_symbol(symbol) is True


def test_empty_symbol_is_not_equity() -> None:
    assert is_equity_symbol("") is False
    assert is_equity_symbol("   ") is False


def test_notifier_market_id_follows_the_shared_classifier() -> None:
    assert normalize_market_id(None, "BTC-USDT-SWAP") == "crypto"
    assert normalize_market_id(None, "BTC-PERP") == "crypto"
    assert normalize_market_id(None, "600519.SH") == "a_share"
    assert normalize_market_id(None, "00700.HK") == "hk_stock"
    assert normalize_market_id(None, "NVDA") == "us_stock"
    assert normalize_market_id("crypto", "NVDA") == "crypto"

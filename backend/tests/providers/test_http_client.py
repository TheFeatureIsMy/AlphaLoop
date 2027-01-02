"""Tests for `app/services/providers/http_client.py` symbol and news-time normalization."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.providers.http_client import (
    base_asset, binance_pair, news_instant, normalize_news_timestamp,
)


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("BTC/USDT", "BTC"),
        ("BTC-USDT", "BTC"),
        ("BTC_USDT", "BTC"),
        ("BTCUSDT", "BTC"),
        ("BTC/USDT:USDT", "BTC"),
        ("BTCUSD_PERP", "BTC"),
        ("BTCUSDT_240329", "BTC"),
        ("ETHBTC", "ETH"),
        ("1000PEPEUSDT", "1000PEPE"),
        ("SOL", "SOL"),
        ("USDT", "USDT"),
        ("600519.SH", "600519.SH"),
        ("", ""),
    ],
)
def test_base_asset_handles_every_pair_shape(symbol, expected):
    assert base_asset(symbol) == expected


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("BTC/USDT", "BTCUSDT"),
        ("BTC-USDT", "BTCUSDT"),
        ("BTC_USDT", "BTCUSDT"),
        ("BTC/USDT:USDT", "BTCUSDT"),
        ("BTCUSDT", "BTCUSDT"),
        ("BTCUSD_PERP", "BTCUSD_PERP"),
        ("BTCUSDT_240329", "BTCUSDT_240329"),
        ("ETH/BTC", "ETHBTC"),
        ("BTC", "BTCUSDT"),
        # A bare ticker that merely ends in a quote-like suffix must still get the USDT quote.
        ("WBTC", "WBTCUSDT"),
        ("", ""),
    ],
)
def test_binance_pair_normalizes_without_inventing_a_quote(symbol, expected):
    assert binance_pair(symbol) == expected


def test_news_instant_reads_every_published_shape():
    assert news_instant("2026-12-29T12:00:00Z") == datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    assert news_instant("2026-12-29T20:00:00+08:00") == datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    assert news_instant("Tue, 02 Dec 2026 10:00:00 GMT") == datetime(2026, 12, 2, 10, tzinfo=timezone.utc)
    assert news_instant(1735668590) == datetime(2024, 12, 31, 18, 9, 50, tzinfo=timezone.utc)
    # A numeric string is the same epoch; a lexicographic sort would rank it below every ISO item.
    assert news_instant("1735668590") == news_instant(1735668590)
    # A naive string states no zone, so it is ordered as if it were UTC.
    assert news_instant("2026-12-29 13:10:00") == datetime(2026, 12, 29, 13, 10, tzinfo=timezone.utc)


@pytest.mark.parametrize("raw", [None, "", "   ", "not a date", True, "1733000000000"])
def test_news_instant_returns_none_for_unusable_values(raw):
    assert news_instant(raw) is None


def test_normalize_news_timestamp_converts_bare_epochs():
    assert normalize_news_timestamp(1735668590) == "2024-12-31T18:09:50+00:00"
    assert normalize_news_timestamp("1735668590") == "2024-12-31T18:09:50+00:00"


def test_normalize_news_timestamp_passes_date_strings_through():
    assert normalize_news_timestamp("2026-12-29T12:00:00Z") == "2026-12-29T12:00:00Z"
    assert normalize_news_timestamp("Tue, 02 Dec 2026 10:00:00 GMT") == "Tue, 02 Dec 2026 10:00:00 GMT"


def test_normalize_news_timestamp_never_fabricates_a_time():
    assert normalize_news_timestamp(None) == ""
    assert normalize_news_timestamp("") == ""
    assert normalize_news_timestamp("   ") == ""

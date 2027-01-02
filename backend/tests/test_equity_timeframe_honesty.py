"""An equity chart must never be drawn from another timeframe's bars.

Before: an intraday request Eastmoney could not serve fell back to Tencent's daily
series, so `?timeframe=1h` on a US ticker returned a single daily bar that the UI
labelled 日内走势; `_EASTMONEY_KLT` also mapped 2h/4h onto the 1h klt.
"""
from __future__ import annotations

from app.services import equity_market_data as emd


def _bar(ts: int) -> dict:
    return {
        "timestamp": ts * 1000,
        "time": ts,
        "open": 1.0,
        "high": 2.0,
        "low": 0.5,
        "close": 1.5,
        "volume": 10.0,
    }


def test_intraday_request_never_falls_back_to_daily_bars(monkeypatch):
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [])
    monkeypatch.setattr(emd, "fetch_tencent_minute_klines", lambda *a, **k: [])
    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [_bar(1)])
    assert emd.fetch_equity_klines("SPY", timeframe="1h") == []


def test_unsupported_bar_size_is_refused_without_any_fetch(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: calls.append(a) or [_bar(1)])
    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: calls.append(a) or [_bar(1)])
    assert emd.fetch_equity_klines("SPY", timeframe="4h") == []
    assert calls == []


def test_eastmoney_never_defaults_an_unknown_timeframe_to_daily():
    # No network call may happen: an unmapped timeframe is refused up front.
    assert emd.fetch_eastmoney_klines("SPY", timeframe="4h") == []


def test_daily_prefers_tencent_then_eastmoney(monkeypatch):
    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [_bar(1), _bar(2)])
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [])
    assert emd.fetch_equity_klines("AAPL", timeframe="1d") == [_bar(1), _bar(2)]

    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [])
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [_bar(2)])
    assert emd.fetch_equity_klines("AAPL", timeframe="1d") == [_bar(2)]


def test_single_bar_daily_series_is_completed_from_the_second_upstream(monkeypatch):
    # Some US tickers answer Tencent with today's row only; one bar is not a series.
    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [_bar(1)])
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [_bar(1), _bar(2), _bar(3)])
    assert emd.fetch_equity_klines("SPY", timeframe="1d") == [_bar(1), _bar(2), _bar(3)]


def test_intraday_prefers_tencent_minute_then_eastmoney(monkeypatch):
    monkeypatch.setattr(emd, "fetch_tencent_minute_klines", lambda *a, **k: [_bar(1), _bar(2)])
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [_bar(9)])
    assert emd.fetch_equity_klines("600519.SH", timeframe="1h") == [_bar(1), _bar(2)]

    monkeypatch.setattr(emd, "fetch_tencent_minute_klines", lambda *a, **k: [])
    assert emd.fetch_equity_klines("600519.SH", timeframe="1h") == [_bar(9)]


def test_tencent_minute_refuses_other_markets_and_unmapped_sizes(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: calls.append(a) or {})
    assert emd.fetch_tencent_minute_klines("NVDA", "1h") == []
    assert emd.fetch_tencent_minute_klines("00700.HK", "1h") == []
    assert emd.fetch_tencent_minute_klines("600519.SH", "1m") == []
    assert emd.fetch_tencent_minute_klines("600519.SH", "4h") == []
    assert calls == []


def test_tencent_minute_bars_are_stamped_in_china_standard_time(monkeypatch):
    from datetime import datetime, timedelta, timezone

    payload = {
        "data": {
            "sh600519": {
                "m60": [
                    ["202612311500", "1564.58", "1568.00", "1574.86", "1563.00", "9534.00", {}, "7.63"],
                ]
            }
        }
    }
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: payload)
    bars = emd.fetch_tencent_minute_klines("600519.SH", "1h", limit=10)
    assert len(bars) == 1
    expected = int(
        datetime(2026, 12, 31, 15, 0, tzinfo=timezone(timedelta(hours=8))).timestamp() * 1000
    )
    assert bars[0]["timestamp"] == expected
    assert (bars[0]["open"], bars[0]["close"], bars[0]["high"], bars[0]["low"]) == (
        1564.58,
        1568.00,
        1574.86,
        1563.00,
    )


def test_effective_timeframe_labels_the_daily_alias():
    assert emd.effective_equity_timeframe("12h") == "1d"
    assert emd.effective_equity_timeframe("1h") == "1h"
    assert emd.effective_equity_timeframe("4h") is None


def test_candles_endpoint_refuses_an_unsupported_equity_timeframe(client):
    res = client.get("/api/v2/trace/candles", params={"symbol": "SPY", "timeframe": "4h"})
    assert res.status_code == 503
    assert "4h" in res.json()["detail"]


def test_candles_endpoint_reports_the_effective_timeframe(client, monkeypatch):
    from app.routers import trace as trace_router

    trace_router._kline_cache.clear()
    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [_bar(1), _bar(2)])
    res = client.get("/api/v2/trace/candles", params={"symbol": "SPY", "timeframe": "12h"})
    assert res.status_code == 200
    body = res.json()
    assert body["timeframe"] == "12h"
    assert body["effective_timeframe"] == "1d"
    assert len(body["candles"]) == 2
    trace_router._kline_cache.clear()


def test_ohlcv_sync_refuses_an_unsupported_equity_timeframe(monkeypatch):
    from app.services.market_data import market_data_service

    monkeypatch.setattr(emd, "fetch_tencent_klines", lambda *a, **k: [_bar(1)])
    monkeypatch.setattr(emd, "fetch_eastmoney_klines", lambda *a, **k: [_bar(1)])
    assert market_data_service.get_ohlcv_sync("SPY", "4h", limit=10) == []


def test_eastmoney_intraday_bars_are_stamped_in_china_standard_time(monkeypatch):
    from datetime import datetime, timedelta, timezone

    payload = {"data": {"klines": ["2026-12-31 15:00,1564.58,1568.00,1574.86,1563.00,9547"]}}
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: payload)
    bars = emd.fetch_eastmoney_klines("600519.SH", timeframe="1h", limit=10)

    assert len(bars) == 1
    expected = int(
        datetime(2026, 12, 31, 15, 0, tzinfo=timezone(timedelta(hours=8))).timestamp() * 1000
    )
    assert bars[0]["timestamp"] == expected


def test_both_upstreams_stamp_the_same_session_minute_identically(monkeypatch):
    """One session minute must never be cached twice under two timestamps."""
    tencent = {
        "data": {
            "sh600519": {
                "m60": [["202612311500", "1564.58", "1568.00", "1574.86", "1563.00", "9534.00"]]
            }
        }
    }
    eastmoney = {"data": {"klines": ["2026-12-31 15:00,1564.58,1568.00,1574.86,1563.00,9547"]}}

    monkeypatch.setattr(
        emd, "_http_get_json", lambda url, timeout=6.0: tencent if "gtimg" in url else eastmoney
    )
    t_bars = emd.fetch_tencent_minute_klines("600519.SH", "1h", limit=10)
    e_bars = emd.fetch_eastmoney_klines("600519.SH", timeframe="1h", limit=10)

    assert t_bars and e_bars
    assert t_bars[0]["timestamp"] == e_bars[0]["timestamp"]


def test_snapshot_row_flags_a_synthesised_book_as_an_unmeasured_spread():
    """`price * 0.9997 / 1.0003` is a placeholder, not a quote: the ~6.0 bps spread it yields must
    never be presented as a measured book."""
    no_quote = emd._build_snapshot_row(
        "AAPL", price=100.0, change_pct=1.0, high=101.0, low=99.0, turnover=1_000.0
    )
    assert abs(no_quote["spread_bps"] - 6.0) < 0.01
    assert no_quote["spread_bps_known"] is False

    quoted = emd._build_snapshot_row(
        "AAPL",
        price=100.0,
        change_pct=1.0,
        high=101.0,
        low=99.0,
        turnover=1_000.0,
        bid=99.99,
        ask=100.01,
    )
    assert abs(quoted["spread_bps"] - 2.0) < 0.01
    assert quoted["spread_bps_known"] is True

    one_sided = emd._build_snapshot_row(
        "AAPL",
        price=100.0,
        change_pct=1.0,
        high=101.0,
        low=99.0,
        turnover=1_000.0,
        bid=99.99,
    )
    assert one_sided["ask"] == 100.03  # the missing side is still synthesised
    assert one_sided["spread_bps_known"] is False


def test_eastmoney_daily_bars_keep_the_utc_midnight_convention(monkeypatch):
    from datetime import datetime, timezone

    payload = {"data": {"klines": ["2026-12-31,1564.58,1568.00,1574.86,1563.00,9547"]}}
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: payload)
    bars = emd.fetch_eastmoney_klines("600519.SH", timeframe="1d", limit=10)

    assert bars[0]["timestamp"] == int(
        datetime(2026, 12, 31, tzinfo=timezone.utc).timestamp() * 1000
    )


def test_snapshot_row_reports_which_figures_the_upstream_published():
    """A field the upstream never published must not render as a measured 0.0 / flat day."""
    unpublished = emd._build_snapshot_row(
        "AAPL",
        price=100.0,
        change_pct=0.0,
        high=100.0,
        low=100.0,
        turnover=0.0,
        change_known=False,
        range_known=False,
        volume_known=False,
    )
    assert unpublished["change_24h_known"] is False
    assert unpublished["range_24h_pct_known"] is False
    assert unpublished["quote_volume_24h_known"] is False
    assert unpublished["bid_ask_known"] is False
    # The placeholder values stay in place for the scoring maths; only the flags change.
    assert unpublished["change_24h_pct"] == 0.0

    published = emd._build_snapshot_row(
        "AAPL",
        price=100.0,
        change_pct=1.5,
        high=101.0,
        low=99.0,
        turnover=1_000.0,
        bid=99.99,
        ask=100.01,
    )
    assert published["change_24h_known"] is True
    assert published["range_24h_pct_known"] is True
    assert published["quote_volume_24h_known"] is True
    assert published["bid_ask_known"] is True


def test_eastmoney_board_marks_dash_fields_as_unknown(monkeypatch):
    """Eastmoney writes "-" for a field it has no value for; that is unknown, not zero."""
    rows = [
        {
            "f12": "600519",
            "f13": 1,
            "f14": "贵州茅台",
            "f2": 1564.58,
            "f3": "-",
            "f4": "-",
            "f5": "-",
            "f6": "-",
            "f15": "-",
            "f16": "-",
            "f17": "-",
            "f18": "-",
        },
        {
            "f12": "000001",
            "f13": 0,
            "f14": "平安银行",
            "f2": 11.5,
            "f3": 1.23,
            "f4": 0.14,
            "f5": 900_000,
            "f6": 1.03e9,
            "f15": 11.6,
            "f16": 11.3,
            "f17": 11.4,
            "f18": 11.36,
        },
    ]
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: {"data": {"diff": rows}})

    board = {r["symbol"]: r for r in emd.fetch_eastmoney_active_board("a_share", limit=20)}
    unknown = board["600519.SH"]
    assert unknown["price"] == 1564.58
    assert unknown["change_24h_known"] is False
    assert unknown["range_24h_pct_known"] is False
    assert unknown["quote_volume_24h_known"] is False

    known = board["000001.SZ"]
    assert known["change_24h_known"] is True
    assert known["range_24h_pct_known"] is True
    assert known["quote_volume_24h_known"] is True


def _tencent_line(code: str, **overrides: str) -> str:
    parts = ["0"] * 40
    parts[1] = code
    parts[2] = "NAME"
    parts[3] = "1564.58"
    for index, value in overrides.items():
        parts[int(index)] = value
    return f'v_{code}="{"~".join(parts)}";'


def test_tencent_batch_marks_empty_fields_as_unknown(monkeypatch):
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: {"data": {"diff": []}})
    monkeypatch.setattr(
        emd,
        "_http_get_text",
        lambda *a, **k: _tencent_line(
            "sh600519",
            **{"4": "", "6": "", "9": "", "19": "", "32": "", "33": "", "34": "", "37": ""},
        ),
    )

    rows = emd.fetch_equity_batch_snapshots(["600519.SH"], include_active_board=False)
    assert len(rows) == 1
    row = rows[0]
    assert row["price"] == 1564.58
    assert row["change_24h_known"] is False
    assert row["range_24h_pct_known"] is False
    assert row["quote_volume_24h_known"] is False
    assert row["bid_ask_known"] is False
    assert row["spread_bps_known"] is False


def test_tencent_batch_keeps_published_figures_known(monkeypatch):
    monkeypatch.setattr(emd, "_http_get_json", lambda *a, **k: {"data": {"diff": []}})
    monkeypatch.setattr(
        emd,
        "_http_get_text",
        lambda *a, **k: _tencent_line(
            "sh600519",
            **{
                "4": "1550.00",
                "6": "9534",
                "9": "1564.50",
                "19": "1564.60",
                "32": "0.94",
                "33": "1570.00",
                "34": "1550.00",
                "37": "148000",
            },
        ),
    )

    row = emd.fetch_equity_batch_snapshots(["600519.SH"], include_active_board=False)[0]
    assert row["change_24h_known"] is True
    assert row["range_24h_pct_known"] is True
    assert row["quote_volume_24h_known"] is True
    assert row["bid_ask_known"] is True
    assert row["spread_bps_known"] is True


def test_regular_session_window_uses_exchange_local_time():
    from datetime import datetime, timezone

    def at(market: str, iso: str):
        return emd.regular_session_open(market, now=datetime.fromisoformat(iso))

    assert at("a_share", "2027-01-04T02:00:00+00:00") is True  # 10:00 CST
    assert at("a_share", "2027-01-04T04:30:00+00:00") is False  # 12:30 CST, lunch break
    assert at("a_share", "2027-01-04T07:30:00+00:00") is False  # 15:30 CST
    assert at("hk_stock", "2027-01-04T01:00:00+00:00") is False  # 09:00 HKT, pre-open
    assert at("us_stock", "2027-01-04T14:30:00+00:00") is True  # 09:30 ET
    assert at("us_stock", "2027-01-04T21:00:00+00:00") is False  # 16:00 ET
    assert at("us_stock", "2027-07-05T14:30:00+00:00") is True  # 10:30 EDT
    assert at("us_stock", "2027-01-02T15:00:00+00:00") is False  # Saturday
    # Crypto has no session window, and unknown must never be reported as closed.
    assert at("crypto", "2027-01-04T02:00:00+00:00") is None


def test_off_session_batch_is_not_labelled_a_live_exchange_snapshot():
    assert emd.snapshot_source_mode([]) == "live_exchange"
    assert emd.snapshot_source_mode([{"regular_session_open": False}]) == "off_session"
    assert (
        emd.snapshot_source_mode([{"regular_session_open": False}, {"symbol": "BTC/USDT"}])
        == "live_exchange"
    )
    assert emd.snapshot_source_mode([{"regular_session_open": None}]) == "live_exchange"


def test_scanner_range_metric_follows_the_producer_flag():
    from app.services.market_scanner_service import score_universe

    base = {
        "symbol": "600519.SH",
        "market_id": "a_share",
        "price": 100.0,
        "change_24h_pct": 1.0,
        "range_24h_pct": 2.0,
        "quote_volume_24h": 1.0e7,
        "spread_bps": 5.0,
        "volume_ratio": 1.2,
    }
    unmeasured = score_universe([{**base, "range_24h_pct_known": False}], preset_id="composite")
    assert unmeasured[0]["metrics"]["range_24h_pct_known"] is False

    measured = score_universe([base], preset_id="composite")
    assert measured[0]["metrics"]["range_24h_pct_known"] is True


def test_tick_payload_and_cache_entry_keep_unpublished_figures_unknown():
    from app.services.providers.realtime import ccxt_ticker_stream as stream

    row = {
        "symbol": "600519.SH",
        "market_id": "a_share",
        "price": 100.0,
        "bid": 99.97,
        "ask": 100.03,
        "change_24h_pct": 0.0,
        "change_24h_known": False,
        "quote_volume_24h": 0.0,
        "quote_volume_24h_known": False,
        "spread_bps": 6.0,
        "spread_bps_known": False,
        "ts": 1,
    }

    tick = stream._tick_payload([row])["600519.SH"]
    assert tick["change_24h_pct"] is None
    assert tick["volume"] is None

    entry = stream._cache_entry(row)
    assert entry["bid"] is None and entry["ask"] is None
    assert entry["change_pct"] is None and entry["volume"] is None

    published = stream._cache_entry({**row, "change_24h_known": True, "spread_bps_known": True})
    assert published["change_pct"] == 0.0
    assert published["bid"] == 99.97

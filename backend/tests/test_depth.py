"""Order-book depth must never invent liquidity or hide an unusable book."""
import pytest

from app.routers import depth as depth_mod


@pytest.fixture(autouse=True)
def _clear_cache():
    depth_mod._depth_cache.clear()
    yield
    depth_mod._depth_cache.clear()


def _book(bids, asks, venue="binance", sequence=42, venue_ts=None):
    return {
        "venue": venue,
        "bids": bids,
        "asks": asks,
        "book_sequence": sequence,
        "venue_ts": venue_ts,
    }


def _only(monkeypatch, *fetchers):
    monkeypatch.setattr(depth_mod, "_FETCHERS", fetchers)


def test_levels_drop_anything_that_is_not_resting_liquidity():
    rows = [
        ["100.0", "1.0"],
        ["101.0", "0"],
        ["102.0", "-3"],
        ["103.0", "abc"],
        ["104.0"],
        "not-a-row",
        [0, 1.0],
        ["-1.0", "1.0"],
        # Parses to inf and passes a `> 0` test, so it has to be dropped explicitly.
        ["1e999", "1.0"],
        ["100.0", "1e999"],
    ]
    assert depth_mod._levels(rows) == [(100.0, 1.0)]


def test_derived_numbers_carry_no_binary_noise(monkeypatch):
    """Float sums and differences of venue decimals publish digits the venue never sent."""
    _only(
        monkeypatch,
        lambda symbol, limit: _book(
            [(0.000001234, 1.2e-07), (0.000001233, 2.4e-07)],
            [(0.000001238, 1.2e-07)],
        ),
    )
    out = depth_mod.depth(symbol="PEPE/USDT", limit=20)

    # `0.000001238 - 0.000001234` in float is 4.000000000000089e-09.
    assert repr(out["spread"]) == "4e-09"
    # `(0.000001234 + 0.000001238) / 2` in float is 1.2360000000000001e-06.
    assert repr(out["mid"]) == "1.236e-06"
    # `1.2e-07 + 2.4e-07` in float is 3.5999999999999994e-07.
    assert repr(out["bids"][1]["cumulative"]) == "3.6e-07"


def test_side_sorts_best_first_and_accumulates_outward():
    # Deliberately unsorted: ordering must never depend on what the venue returned.
    bids = depth_mod._side([(99.0, 2.0), (100.0, 1.0), (98.0, 3.0)], descending=True, limit=10)
    assert [lv["price"] for lv in bids] == [100.0, 99.0, 98.0]
    assert [lv["cumulative"] for lv in bids] == [1.0, 3.0, 6.0]

    asks = depth_mod._side([(101.0, 1.0), (103.0, 2.0), (102.0, 4.0)], descending=False, limit=10)
    assert [lv["price"] for lv in asks] == [101.0, 102.0, 103.0]
    assert [lv["cumulative"] for lv in asks] == [1.0, 5.0, 7.0]


def test_side_truncates_to_limit():
    levels = [(float(p), 1.0) for p in range(100, 120)]
    assert len(depth_mod._side(levels, descending=True, limit=5)) == 5


def test_healthy_payload_derives_spread_and_mid(monkeypatch):
    _only(
        monkeypatch,
        lambda symbol, limit: _book([(99.0, 2.0), (98.0, 1.0)], [(101.0, 3.0), (102.0, 1.0)]),
    )
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)

    assert out["state"] == "healthy"
    assert out["reason_codes"] == []
    assert out["venue"] == "binance"
    assert out["best_bid"] == 99.0
    assert out["best_ask"] == 101.0
    assert out["mid"] == 100.0
    assert out["spread"] == pytest.approx(2.0)
    assert out["spread_pct"] == pytest.approx(2.0)
    # A sequence id must stay a sequence id; it is not a timestamp.
    assert out["book_sequence"] == 42
    assert out["venue_ts"] is None


def test_unavailable_when_no_venue_answers(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: None, lambda symbol, limit: None)
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)

    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["depth_source_unavailable"]
    assert out["venue"] is None
    assert out["bids"] == [] and out["asks"] == []
    # An empty book under a healthy state would read as "no liquidity".
    for key in ("best_bid", "best_ask", "mid", "spread", "spread_pct", "book_sequence", "venue_ts"):
        assert out[key] is None, key


def test_unavailable_when_a_fetcher_raises(monkeypatch):
    def boom(symbol, limit):
        raise RuntimeError("venue down")

    _only(monkeypatch, boom)
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)
    assert out["state"] == "data_source_unavailable"


def test_incomplete_book_is_unavailable(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: _book([(99.0, 1.0)], []))
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["book_incomplete"]


def test_one_sided_venue_is_skipped_for_a_complete_one(monkeypatch):
    _only(
        monkeypatch,
        lambda symbol, limit: _book([(99.0, 1.0)], [], venue="binance"),
        lambda symbol, limit: _book([(98.0, 2.0)], [(101.0, 1.0)], venue="okx"),
    )
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)
    assert out["state"] == "healthy"
    assert out["venue"] == "okx"
    assert out["best_bid"] == 98.0


def test_crossed_book_is_reported_not_smoothed(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: _book([(100.5, 1.0)], [(100.4, 1.0)]))
    out = depth_mod.depth(symbol="BTC/USDT", limit=20)

    assert out["state"] == "healthy"
    assert out["reason_codes"] == ["book_crossed"]
    assert out["spread"] == pytest.approx(-0.1)


def test_equity_symbol_has_no_depth_source(monkeypatch):
    def never_called(symbol, limit):
        raise AssertionError("equity symbols must not reach a crypto venue")

    _only(monkeypatch, never_called)
    out = depth_mod.depth(symbol="AAPL", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["equity_depth_unsupported"]


def test_blank_symbol_is_unavailable():
    out = depth_mod.depth(symbol="   ", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["symbol_required"]


def test_limit_is_clamped_before_reaching_a_venue(monkeypatch):
    seen = {}

    def capture(symbol, limit):
        seen["limit"] = limit
        return _book([(99.0, 1.0)], [(101.0, 1.0)])

    _only(monkeypatch, capture)
    depth_mod.depth(symbol="BTC/USDT", limit=5000)
    assert seen["limit"] == 50

    depth_mod._depth_cache.clear()
    depth_mod.depth(symbol="BTC/USDT", limit=1)
    assert seen["limit"] == 5


def test_second_call_within_ttl_is_served_from_cache(monkeypatch):
    calls = {"n": 0}

    def counting(symbol, limit):
        calls["n"] += 1
        return _book([(99.0, 1.0)], [(101.0, 1.0)])

    _only(monkeypatch, counting)
    depth_mod.depth(symbol="BTC/USDT", limit=20)
    depth_mod.depth(symbol="BTC/USDT", limit=20)
    assert calls["n"] == 1


def test_venue_ts_is_parsed_from_epoch_milliseconds():
    assert depth_mod._epoch_ms_to_iso("1700000000000") == "2023-11-14T22:13:20+00:00"
    assert depth_mod._epoch_ms_to_iso(None) is None
    assert depth_mod._epoch_ms_to_iso("not-a-time") is None
    assert depth_mod._epoch_ms_to_iso("0") is None


def test_pair_normalisation():
    assert depth_mod._pair("btc/usdt") == "BTCUSDT"
    assert depth_mod._pair("ETH-USDC") == "ETHUSDC"
    assert depth_mod._pair("SOL") == "SOLUSDT"
    assert depth_mod._okx_inst("btc/usdt") == "BTC-USDT"

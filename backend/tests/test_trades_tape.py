"""The trade tape must never invent a print, a side or an order."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import trades_tape as tape_mod


@pytest.fixture(autouse=True)
def _clear_cache():
    tape_mod._trades_cache.clear()
    yield
    tape_mod._trades_cache.clear()


def _row(trade_id, price="100.0", qty="1.0", time_ms=1_700_000_000_000, buyer_is_maker=False):
    return {
        "id": trade_id,
        "price": price,
        "qty": qty,
        "quoteQty": "100.0",
        "time": time_ms,
        "isBuyerMaker": buyer_is_maker,
        "isBestMatch": True,
    }


def _only(monkeypatch, fetcher):
    monkeypatch.setattr(tape_mod, "_fetch_binance", fetcher)


def test_side_is_the_taker_direction(monkeypatch):
    """`isBuyerMaker` describes the maker, so the taker — the printed side — is its opposite."""
    _only(
        monkeypatch,
        lambda symbol, limit: [
            _row(1, buyer_is_maker=False),
            _row(2, buyer_is_maker=True),
        ],
    )
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    by_id = {p["id"]: p for p in out["trades"]}
    assert by_id["1"]["side"] == "buy"
    assert by_id["2"]["side"] == "sell"


def test_prints_are_newest_first_with_the_trade_id_breaking_ties(monkeypatch):
    """Several prints share a millisecond, so the venue's own sequence decides their order."""
    _only(
        monkeypatch,
        lambda symbol, limit: [
            _row(10, time_ms=1_700_000_000_000),
            _row(12, time_ms=1_700_000_000_500),
            _row(11, time_ms=1_700_000_000_000),
        ],
    )
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    assert [p["id"] for p in out["trades"]] == ["12", "11", "10"]
    assert out["venue_ts"] == "2023-11-14T22:13:20.500000+00:00"


def test_no_number_is_derived_from_another(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: [_row(1, price="49206.76000000", qty="0.00020000")])
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    print_ = out["trades"][0]
    assert print_["price"] == 49206.76
    assert print_["size"] == 0.0002
    assert out["state"] == "healthy"
    assert out["venue"] == "binance"
    assert out["reason_codes"] == []
    assert out["dropped_rows"] == 0


def test_unusable_rows_are_dropped_and_counted(monkeypatch):
    rows = [
        _row(1),
        _row(2, price="0"),
        _row(3, qty="-1"),
        _row(4, price="abc"),
        # Parses to inf and passes a `> 0` test, so it has to be dropped explicitly.
        _row(5, price="1e999"),
        _row(6, qty="1e999"),
        {"id": "7", "price": "1", "qty": "1", "time": 1_700_000_000_000, "isBuyerMaker": False},
        {"id": 8, "price": "1", "qty": "1", "isBuyerMaker": False},
        {"id": 9, "price": "1", "qty": "1", "time": 1_700_000_000_000, "isBuyerMaker": "false"},
        {"id": 10, "price": "1", "qty": "1", "time": 0, "isBuyerMaker": False},
        {"price": "1", "qty": "1", "time": 1_700_000_000_000, "isBuyerMaker": False},
        "not-a-row",
    ]
    _only(monkeypatch, lambda symbol, limit: rows)
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    assert [p["id"] for p in out["trades"]] == ["1"]
    assert out["dropped_rows"] == len(rows) - 1
    # A thinned tape must say so rather than pass for a complete one.
    assert out["reason_codes"] == ["rows_unusable"]


def test_unavailable_when_the_venue_does_not_answer(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: None)
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["trades_source_unavailable"]
    assert out["venue"] is None
    assert out["venue_ts"] is None
    # An empty tape under a healthy state would read as "nobody is trading this pair".
    assert out["trades"] == []


def test_unavailable_when_the_fetcher_raises(monkeypatch):
    def boom(symbol, limit):
        raise RuntimeError("venue down")

    _only(monkeypatch, boom)
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["trades_source_unavailable"]


def test_answered_but_unusable_is_a_different_fact(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: [_row(1, price="0"), _row(2, qty="0")])
    out = tape_mod.trades(symbol="BTC/USDT", limit=20)

    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["trades_incomplete"]
    assert out["dropped_rows"] == 2


def test_equity_symbol_has_no_tape_source(monkeypatch):
    def never_called(symbol, limit):
        raise AssertionError("equity symbols must not reach a crypto venue")

    _only(monkeypatch, never_called)
    out = tape_mod.trades(symbol="AAPL", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["equity_trades_unsupported"]


def test_blank_symbol_is_unavailable():
    out = tape_mod.trades(symbol="   ", limit=20)
    assert out["state"] == "data_source_unavailable"
    assert out["reason_codes"] == ["symbol_required"]


def test_limit_is_clamped_before_reaching_a_venue(monkeypatch):
    seen = {}

    def capture(symbol, limit):
        seen["limit"] = limit
        return [_row(1)]

    _only(monkeypatch, capture)
    tape_mod.trades(symbol="BTC/USDT", limit=5000)
    assert seen["limit"] == 100

    tape_mod._trades_cache.clear()
    tape_mod.trades(symbol="BTC/USDT", limit=1)
    assert seen["limit"] == 10


def test_second_call_within_ttl_is_served_from_cache(monkeypatch):
    calls = {"n": 0}

    def counting(symbol, limit):
        calls["n"] += 1
        return [_row(1)]

    _only(monkeypatch, counting)
    tape_mod.trades(symbol="BTC/USDT", limit=20)
    tape_mod.trades(symbol="BTC/USDT", limit=20)
    assert calls["n"] == 1


def test_epoch_ms_parsing():
    assert tape_mod._epoch_ms(1_700_000_000_000) == 1_700_000_000_000
    assert tape_mod._epoch_ms("1700000000000") == 1_700_000_000_000
    assert tape_mod._epoch_ms(0) is None
    assert tape_mod._epoch_ms(None) is None
    assert tape_mod._epoch_ms("not-a-time") is None
    # A bool is an int in Python; a flag must never be read as a timestamp.
    assert tape_mod._epoch_ms(True) is None


def test_pair_normalisation():
    assert tape_mod._pair("btc/usdt") == "BTCUSDT"
    assert tape_mod._pair("ETH-USDC") == "ETHUSDC"
    assert tape_mod._pair("SOL") == "SOLUSDT"


def test_endpoint_is_mounted(monkeypatch):
    _only(monkeypatch, lambda symbol, limit: [_row(1, buyer_is_maker=True)])
    resp = TestClient(app).get("/api/v2/markets/trades?symbol=BTC/USDT&limit=10")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["state"] == "healthy"
    assert body["trades"][0]["side"] == "sell"

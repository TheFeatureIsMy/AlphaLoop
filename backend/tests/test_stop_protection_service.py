"""StopProtectionService must never present an unmeasured price as the current price.

The service used to read prices from Freqtrade's `/performance`, which carries no
`current_rate`, so every position fell back to its entry price and every position was
labelled long. Prices and side now come from `/status`, and an unknown price is flagged
instead of being replaced by the entry price.
"""

import asyncio

from app.services.stop_protection_service import StopProtectionService

OPEN_TRADE = {
    "id": 7,
    "symbol": "BTC/USDT",
    "avg_price": 100.0,
    "side": "long",
    "stop_loss_price": 95.0,
}


class _DB:
    def __init__(self, trades):
        self._trades = trades

    def is_available(self):
        return True

    def get_open_trades(self):
        return self._trades


class _Client:
    def __init__(self, payload):
        self._payload = payload

    async def get_status(self):
        return self._payload

    async def get_performance(self):
        return [{"pair": "BTC/USDT", "profit": 1.0, "profit_ratio": 0.01, "count": 1}]


def _service(trades, payload):
    svc = StopProtectionService()
    svc._ft_db = _DB(trades)
    svc._ft_client = _Client(payload)
    return svc


def test_current_price_and_side_come_from_status():
    result = asyncio.run(
        _service(
            [OPEN_TRADE],
            [{"trade_id": 7, "pair": "BTC/USDT", "current_rate": 123.5, "is_short": True}],
        ).get_all()
    )

    (pos,) = result.positions
    assert pos.entry_price == 100.0
    assert pos.current_price == 123.5
    assert pos.side == "short"
    assert "current_price_unavailable" not in pos.reason_codes
    assert "side_unverified" not in pos.reason_codes
    assert "exchange_stop_available" in pos.reason_codes


def test_unknown_price_is_flagged_and_never_replaced_by_entry_price():
    result = asyncio.run(_service([OPEN_TRADE], {"error": "connection refused"}).get_all())

    (pos,) = result.positions
    assert pos.current_price == 0.0
    assert pos.current_price != pos.entry_price
    assert "current_price_unavailable" in pos.reason_codes
    assert "side_unverified" in pos.reason_codes


def test_status_without_current_rate_yields_no_price():
    result = asyncio.run(
        _service([OPEN_TRADE], [{"trade_id": 7, "pair": "BTC/USDT", "profit_ratio": 0.01}]).get_all()
    )

    (pos,) = result.positions
    assert pos.current_price == 0.0
    assert "current_price_unavailable" in pos.reason_codes
    assert "side_unverified" in pos.reason_codes


def test_ambiguous_pair_match_is_not_attributed_to_another_trade():
    trades = [OPEN_TRADE, {**OPEN_TRADE, "id": 8, "avg_price": 200.0}]
    payload = [
        {"pair": "BTC/USDT", "current_rate": 123.5, "is_short": False},
        {"pair": "BTC/USDT", "current_rate": 210.0, "is_short": False},
    ]

    result = asyncio.run(_service(trades, payload).get_all())

    assert [p.current_price for p in result.positions] == [0.0, 0.0]
    assert all("current_price_unavailable" in p.reason_codes for p in result.positions)


# ── overall_state must follow the per-position verification ─────────────────
#
# `state` was the constant "healthy", so a result whose prices, sides or stops
# could not be verified still rendered as fully protected.


def test_unverified_position_is_never_summarised_as_healthy():
    result = asyncio.run(_service([OPEN_TRADE], {"error": "connection refused"}).get_all())

    assert result.state == "warning"
    assert result.reason_codes == ["current_price_unavailable", "side_unverified"]


def test_fully_verified_position_stays_healthy():
    result = asyncio.run(
        _service(
            [OPEN_TRADE],
            [{"trade_id": 7, "pair": "BTC/USDT", "current_rate": 123.5, "is_short": False}],
        ).get_all()
    )

    assert result.state == "healthy"
    assert result.reason_codes == []


def test_missing_exchange_stop_downgrades_the_overall_state():
    trade = {**OPEN_TRADE, "stop_loss_price": None}
    result = asyncio.run(
        _service(
            [trade],
            [{"trade_id": 7, "pair": "BTC/USDT", "current_rate": 123.5, "is_short": False}],
        ).get_all()
    )

    (pos,) = result.positions
    assert "stop_calculation_pending" in pos.reason_codes
    assert result.state == "warning"
    assert result.reason_codes == ["stop_calculation_pending"]


def test_one_unverified_position_downgrades_the_whole_result():
    trades = [OPEN_TRADE, {**OPEN_TRADE, "id": 8, "symbol": "ETH/USDT", "avg_price": 200.0}]
    payload = [{"trade_id": 7, "pair": "BTC/USDT", "current_rate": 123.5, "is_short": False}]

    result = asyncio.run(_service(trades, payload).get_all())

    assert [p.current_price for p in result.positions] == [123.5, 0.0]
    assert result.state == "warning"
    assert result.reason_codes == ["current_price_unavailable", "side_unverified"]

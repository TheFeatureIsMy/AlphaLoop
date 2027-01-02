"""Tests for execution BFF endpoints."""
import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_cancel_single_order(monkeypatch):
    cancelled = {}

    class FakeClient:
        async def cancel_order(self, order_id):
            cancelled["id"] = order_id
            return {"status": "ok"}

    monkeypatch.setattr(
        "app.services.freqtrade_client.FreqtradeClient",
        lambda *a, **k: FakeClient(),
    )
    resp = client.post("/api/execution/orders/abc-123/cancel")
    assert resp.status_code == 200
    body = resp.json()
    assert body["cancelled_order_id"] == "abc-123"
    assert body["status"] == "cancelled"
    assert cancelled["id"] == "abc-123"


def test_cancel_all_orders(monkeypatch):
    cancelled = []

    class FakeClient:
        async def get_status(self):
            return [
                {
                    "trade_id": "t1",
                    "orders": [
                        {"order_id": "o1", "status": "open"},
                        {"order_id": "o2", "status": "open"},
                    ],
                },
                {
                    "trade_id": "t2",
                    "orders": [
                        {"order_id": "o3", "status": "open"},
                    ],
                },
            ]

        async def cancel_order(self, order_id):
            cancelled.append(order_id)
            return {"status": "ok"}

    monkeypatch.setattr(
        "app.services.freqtrade_client.FreqtradeClient",
        lambda *a, **k: FakeClient(),
    )
    resp = client.post("/api/execution/orders/cancel-all")
    assert resp.status_code == 200
    body = resp.json()
    assert body["affected_count"] == 3
    assert body["status"] == "cancelled"
    assert len(cancelled) == 3


def test_force_close_all_positions(monkeypatch):
    closed = []

    class FakeClient:
        async def get_status(self):
            return [
                {"trade_id": "t1", "is_open": True},
                {"trade_id": "t2", "is_open": True},
                {"trade_id": "t3", "is_open": True},
            ]

        async def forceexit(self, trade_id):
            closed.append(trade_id)
            return {"status": "ok"}

    monkeypatch.setattr(
        "app.services.freqtrade_client.FreqtradeClient",
        lambda *a, **k: FakeClient(),
    )
    resp = client.post("/api/execution/positions/force-close-all")
    assert resp.status_code == 200
    body = resp.json()
    assert body["affected_count"] == 3
    assert body["status"] == "closed"
    assert len(closed) == 3


def test_close_single_position(monkeypatch):
    closed = {}

    class FakeClient:
        async def forceexit(self, trade_id):
            closed["id"] = trade_id
            return {"status": "ok"}

    monkeypatch.setattr(
        "app.services.freqtrade_client.FreqtradeClient",
        lambda *a, **k: FakeClient(),
    )
    resp = client.post("/api/execution/positions/pos-42/close")
    assert resp.status_code == 200
    body = resp.json()
    assert body["closed_position_id"] == "pos-42"
    assert body["status"] == "closed"
    assert closed["id"] == "pos-42"


# ── M2: per-session counts must not double-count across same-provider accounts ──


def _direct_broker_center(monkeypatch, overview: dict) -> dict:
    import asyncio

    from app.routers import execution_bff
    from app.services.broker_execution_service import BrokerExecutionService

    async def _fake_get_overview(self, db, tenant_id=None):
        return overview

    monkeypatch.setattr(BrokerExecutionService, "get_overview", _fake_get_overview)
    return asyncio.run(execution_bff._direct_broker_fallback_center(None, None))


def test_sessions_do_not_double_count_across_same_provider_accounts(monkeypatch):
    """Before: matching was on `provider` only, so two OKX accounts each reported
    all 3 positions (per-session sum 6 vs total_open_positions 3)."""
    overview = {
        "accounts": [
            {"provider": "okx", "account_id": "OKX-A", "mode": "live", "currency": "USD"},
            {"provider": "okx", "account_id": "OKX-B", "mode": "live", "currency": "USD"},
        ],
        "positions": [
            {"provider": "okx", "account_id": "OKX-A", "symbol": "BTC-USDT-SWAP"},
            {"provider": "okx", "account_id": "OKX-A", "symbol": "ETH-USDT-SWAP"},
            {"provider": "okx", "account_id": "OKX-B", "symbol": "SOL-USDT-SWAP"},
        ],
        "orders": [
            {"provider": "okx", "account_id": "OKX-B", "status": "open", "symbol": "XRP-USDT-SWAP"},
            {"provider": "okx", "account_id": "OKX-A", "status": "filled", "symbol": "DOGE-USDT-SWAP"},
        ],
    }
    body = _direct_broker_center(monkeypatch, overview)
    sessions = body["sessions"]

    assert [s["open_positions"] for s in sessions] == [2, 1]
    assert [s["pending_orders"] for s in sessions] == [0, 1]
    assert sum(s["open_positions"] for s in sessions) == body["total_open_positions"] == 3
    assert sum(s["pending_orders"] for s in sessions) == body["total_pending_orders"] == 1
    assert "session_attribution_ambiguous" not in body["reason_codes"]


def test_ambiguous_session_attribution_is_reported(monkeypatch):
    """The adapters stamp only `provider` on positions/orders, so two accounts on
    the same exchange cannot be split — that must be surfaced, not silently wrong."""
    overview = {
        "accounts": [
            {"provider": "okx", "account_id": "OKX-A", "mode": "live", "currency": "USD"},
            {"provider": "okx", "account_id": "OKX-B", "mode": "live", "currency": "USD"},
        ],
        "positions": [{"provider": "okx", "symbol": "BTC-USDT-SWAP"}],
        "orders": [],
    }
    body = _direct_broker_center(monkeypatch, overview)
    assert "session_attribution_ambiguous" in body["reason_codes"]
    assert body["total_open_positions"] == 1


def test_single_account_per_provider_is_not_flagged(monkeypatch):
    overview = {
        "accounts": [
            {"provider": "okx", "account_id": "OKX-A", "mode": "live", "currency": "USD"},
            {"provider": "alpaca", "account_id": "PA-1", "mode": "live", "currency": "USD"},
        ],
        "positions": [
            {"provider": "okx", "symbol": "BTC-USDT-SWAP"},
            {"provider": "alpaca", "symbol": "AAPL"},
        ],
        "orders": [],
    }
    body = _direct_broker_center(monkeypatch, overview)
    assert "session_attribution_ambiguous" not in body["reason_codes"]
    assert [s["open_positions"] for s in body["sessions"]] == [1, 1]


# ── Position figures must stay unknown, never a fabricated zero ──


def _direct_broker_orders(monkeypatch, overview: dict) -> dict:
    import asyncio

    from app.routers import execution_bff
    from app.services.broker_execution_service import BrokerExecutionService

    async def _fake_get_overview(self, db, tenant_id=None):
        return overview

    monkeypatch.setattr(BrokerExecutionService, "get_overview", _fake_get_overview)
    return asyncio.run(execution_bff._direct_broker_fallback_orders(None, None))


def test_broker_position_without_a_mark_price_is_unknown_not_zero(monkeypatch):
    """LongPort publishes no last price / P&L. Before: `float(x or 0)` rendered $0.00 price
    and $0.00 P&L for a position nobody measured."""
    overview = {
        "accounts": [{"provider": "longport", "account_id": "LP-1", "mode": "live", "currency": "HKD"}],
        "positions": [
            {
                "provider": "longport",
                "symbol": "700.HK",
                "side": "long",
                "qty": 100.0,
                "avg_entry_price": 380.5,
                "current_price": None,
                "unrealized_pnl": None,
                "market_value": None,
            }
        ],
        "orders": [],
    }
    (pos,) = _direct_broker_orders(monkeypatch, overview)["positions"]

    assert pos["current_price"] == 0.0
    assert pos["current_price_known"] is False
    assert pos["unrealized_pnl_known"] is False
    # No published input means no percentage may be derived either.
    assert pos["unrealized_pnl_pct"] == 0.0
    assert pos["unrealized_pnl_pct_known"] is False


def test_broker_position_derives_pct_only_from_published_figures(monkeypatch):
    overview = {
        "accounts": [{"provider": "okx", "account_id": "OKX-A", "mode": "live", "currency": "USDT"}],
        "positions": [
            {
                "provider": "okx",
                "symbol": "BTC-USDT-SWAP",
                "side": "short",
                "qty": 2.0,
                "avg_entry_price": 100.0,
                "current_price": 90.0,
                "unrealized_pnl": None,
            }
        ],
        "orders": [],
    }
    (pos,) = _direct_broker_orders(monkeypatch, overview)["positions"]

    assert pos["current_price"] == 90.0
    assert pos["current_price_known"] is True
    # The broker published no P&L, so only the price-derived percentage is known.
    assert pos["unrealized_pnl_known"] is False
    assert pos["unrealized_pnl_pct"] == pytest.approx(10.0)
    assert pos["unrealized_pnl_pct_known"] is True


def test_broker_position_keeps_a_published_flat_pnl_known(monkeypatch):
    overview = {
        "accounts": [{"provider": "alpaca", "account_id": "PA-1", "mode": "live", "currency": "USD"}],
        "positions": [
            {
                "provider": "alpaca",
                "symbol": "AAPL",
                "side": "long",
                "qty": 10.0,
                "avg_entry_price": 100.0,
                "current_price": 100.0,
                "unrealized_pnl": 0.0,
                "unrealized_pnl_pct": 0.0,
            }
        ],
        "orders": [],
    }
    (pos,) = _direct_broker_orders(monkeypatch, overview)["positions"]

    assert pos["unrealized_pnl"] == 0.0
    assert pos["unrealized_pnl_known"] is True
    assert pos["unrealized_pnl_pct_known"] is True


def test_freqtrade_position_without_current_rate_does_not_echo_the_entry_price():
    """`trade.get("current_rate", entry_price)` reported the cost basis as the mark price."""
    from app.routers.execution_bff import _freqtrade_position

    pos = _freqtrade_position(
        {"open_rate": 100.0, "amount": 2.0, "profit_abs": None, "profit_ratio": None},
        "7",
        "BTC/USDT",
        "long",
    )

    assert pos.avg_entry_price == 100.0
    assert pos.current_price == 0.0
    assert pos.current_price_known is False
    assert pos.unrealized_pnl_known is False
    assert pos.unrealized_pnl_pct_known is False


def test_freqtrade_position_converts_the_published_ratio_to_percent():
    from app.routers.execution_bff import _freqtrade_position

    pos = _freqtrade_position(
        {"open_rate": 100.0, "amount": 2.0, "current_rate": 105.0, "profit_abs": 10.0, "profit_ratio": 0.05},
        "7",
        "BTC/USDT",
        "long",
    )

    assert pos.current_price == 105.0
    assert pos.current_price_known is True
    assert pos.unrealized_pnl == 10.0
    assert pos.unrealized_pnl_known is True
    # freqtrade publishes profit_ratio as a fraction; the wire field is a percent.
    assert pos.unrealized_pnl_pct == pytest.approx(5.0)
    assert pos.unrealized_pnl_pct_known is True

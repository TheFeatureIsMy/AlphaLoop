"""Integration tests for Paper Broker real order lifecycle (pending -> open -> closed / cancelled & capital reset)."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch


def test_paper_limit_order_pending_cancel_and_fill_lifecycle(client):
    # Reset paper account cleanly before test
    reset0 = client.post(
        "/api/v2/brokers/paper/account/reset",
        json={"starting_equity": 100000.0, "clear_positions": True},
    )
    assert reset0.status_code == 200
    acc0 = reset0.json()
    assert acc0["starting_equity"] == 100000.0
    assert acc0["equity"] == 100000.0
    assert acc0["open_count"] == 0
    assert acc0["pending_count"] == 0

    # 1. Submit a non-marketable LIMIT BUY below live price -> must rest as `pending`
    with patch(
        "app.services.market_data_bus.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": 100000.0}),
    ):
        lim_resp = client.post(
            "/api/v2/brokers/orders",
            json={
                "symbol": "BTC/USDT",
                "side": "buy",
                "qty": 0.1,
                "order_type": "limit",
                "limit_price": 95000.0,
                "stop_loss": 90000.0,
                "take_profit": 105000.0,
                "provider_name": "paper",
            },
        )
    assert lim_resp.status_code == 200
    lim = lim_resp.json()
    assert lim["status"] == "pending"
    assert lim["order_type"] == "limit"
    assert lim["fill_price"] is None
    assert lim["limit_price"] == 95000.0
    order_id = lim["order_id"]

    # Account summary reflects frozen margin & reduced buying power
    acc1 = client.get("/api/v2/brokers/paper/account").json()
    assert acc1["pending_count"] == 1
    assert acc1["open_count"] == 0
    assert acc1["frozen_margin"] == 9500.0
    assert acc1["buying_power"] == 90500.0

    # 2. Cancel the pending limit order -> transitions to `cancelled` and releases frozen margin
    cancel_resp = client.delete(f"/api/v2/brokers/orders/paper/{order_id}")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    acc2 = client.get("/api/v2/brokers/paper/account").json()
    assert acc2["pending_count"] == 0
    assert acc2["cancelled_count"] == 1
    assert acc2["frozen_margin"] == 0.0
    assert acc2["buying_power"] == 100000.0
    assert acc2["win_rate_pct"] is None

    # 3. Submit another LIMIT BUY at 98,000 while live price is 100,000
    with patch(
        "app.services.market_data_bus.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": 100000.0}),
    ):
        lim2_resp = client.post(
            "/api/v2/brokers/orders",
            json={
                "symbol": "BTC/USDT",
                "side": "buy",
                "qty": 0.1,
                "order_type": "limit",
                "limit_price": 98000.0,
                "stop_loss": 92000.0,
                "take_profit": 108000.0,
                "provider_name": "paper",
            },
        )
    assert lim2_resp.status_code == 200
    assert lim2_resp.json()["status"] == "pending"
    sig_id2 = lim2_resp.json()["signal_id"]

    # Price drops to 97,500 -> refresh auto-fills pending limit order into `open`
    with patch(
        "app.services.paper_signal_service.PaperSignalService._batch_fetch_prices",
        return_value={"BTC/USDT": 97500.0},
    ):
        ref_resp = client.post("/api/v2/signals/paper-positions/refresh")
    assert ref_resp.status_code == 200
    ref_data = ref_resp.json()
    assert ref_data["filled"] == 1
    assert ref_data["open"] == 1
    assert ref_data["pending"] == 0

    # Price rallies to 108,500 (above TP 108,000) -> auto-triggers take_profit close!
    with patch(
        "app.services.paper_signal_service.PaperSignalService._batch_fetch_prices",
        return_value={"BTC/USDT": 108500.0},
    ):
        ref2_resp = client.post("/api/v2/signals/paper-positions/refresh")
    assert ref2_resp.status_code == 200
    assert ref2_resp.json()["closed"] == 1

    acc3 = client.get("/api/v2/brokers/paper/account").json()
    assert acc3["open_count"] == 0
    assert acc3["closed_count"] == 1
    assert acc3["realized_pnl"] > 0
    assert acc3["equity"] == round(100000.0 + acc3["realized_pnl"], 2)
    assert acc3["win_rate_pct"] == 100.0

    # Verify positions list contains our closed winning trade
    pos_resp = client.get("/api/v2/signals/paper-positions")
    assert pos_resp.status_code == 200
    positions = pos_resp.json()["positions"]
    closed_match = next(p for p in positions if p["signal_id"] == sig_id2)
    assert closed_match["status"] == "closed"
    assert closed_match["exit_reason"] == "take_profit"

    # 4. Adjust starting equity without clearing history
    adj = client.post(
        "/api/v2/brokers/paper/account/reset",
        json={"starting_equity": 50000.0, "clear_positions": False},
    )
    assert adj.status_code == 200
    adj_acc = adj.json()
    assert adj_acc["starting_equity"] == 50000.0
    assert adj_acc["closed_count"] == 1
    assert adj_acc["equity"] == round(50000.0 + adj_acc["realized_pnl"], 2)

    # 5. Full reset clears positions and sets new starting capital
    full_reset = client.post(
        "/api/v2/brokers/paper/account/reset",
        json={"starting_equity": 25000.0, "clear_positions": True},
    )
    assert full_reset.status_code == 200
    r_acc = full_reset.json()
    assert r_acc["starting_equity"] == 25000.0
    assert r_acc["equity"] == 25000.0
    assert r_acc["closed_count"] == 0
    assert r_acc["cancelled_count"] == 0


def test_paper_marketable_limit_and_market_order_fill_immediately(client):
    client.post(
        "/api/v2/brokers/paper/account/reset",
        json={"starting_equity": 100000.0, "clear_positions": True},
    )

    # Marketable limit buy (limit 150 >= live 140) fills immediately at live price 140
    with patch(
        "app.services.market_data_bus.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "NVDA", "price": 140.0}),
    ):
        resp = client.post(
            "/api/v2/brokers/orders",
            json={
                "symbol": "NVDA",
                "side": "buy",
                "qty": 10,
                "order_type": "limit",
                "limit_price": 150.0,
                "provider_name": "paper",
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "filled"
    assert data["fill_price"] == 140.0
    assert data["notional_usd"] == 1400.0

"""Tests for Batch 3 roadmap deliverables:
- Alpaca, LongPort, QMTBridge broker adapters + HMAC signing + normalization
- Multi-asset broker execution router (/api/v2/brokers/*) market routing & risk firewall gate
- WebSocket market_ticks real-time broadcast helper & ConnectionManager subscriber tracking
- Bulk .env import for Alpaca / LongPort / QMT Bridge
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from app.routers.websocket import ConnectionManager
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.providers.base import ProviderCategory
from app.services.providers.categories import register_all
from app.services.providers.categories.cex.alpaca import AlpacaProvider
from app.services.providers.categories.cex.longport import (
    LongPortProvider,
    normalize_longport_symbol,
    sign_longport_request,
)
from app.services.providers.categories.cex.qmt_bridge import QMTBridgeProvider
from app.services.providers.realtime.ccxt_ticker_stream import (
    broadcast_market_ticks,
    send_market_tick_snapshot,
)
from app.services.providers.registry import registry

register_all()


def _mock_aiohttp_response(status: int, json_payload):
    resp = MagicMock()
    resp.status = status
    resp.headers = {}
    resp.json = AsyncMock(return_value=json_payload)
    resp.text = AsyncMock(return_value=str(json_payload))
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    session.get = MagicMock(return_value=resp)
    session.request = MagicMock(return_value=resp)
    session.delete = MagicMock(return_value=resp)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


def test_stock_brokers_registered_and_alpaca_paper_flow():
    cex_names = set(registry.list_providers(ProviderCategory.CEX))
    assert {"alpaca", "longport", "qmt_bridge"}.issubset(cex_names)

    alpaca = AlpacaProvider()
    creds = {"api_key": "PK_TEST", "api_secret": "SEC_TEST"}

    sess_ok = _mock_aiohttp_response(200, {"id": "acc-1", "equity": "100000", "cash": "85000", "buying_power": "170000"})
    with patch("app.services.providers.categories.cex.alpaca.aiohttp.ClientSession", return_value=sess_ok):
        hc = asyncio.run(alpaca.test_connection(creds, {"mode": "paper"}))
        assert hc.success is True
        acc = asyncio.run(alpaca.get_account(creds, {"mode": "paper"}))
        assert acc["equity"] == 100000.0
        assert acc["mode"] == "paper"

    sess_ord = _mock_aiohttp_response(200, {"id": "ord-99", "symbol": "NVDA", "side": "buy", "type": "market", "qty": "5", "status": "accepted"})
    with patch("app.services.providers.categories.cex.alpaca.aiohttp.ClientSession", return_value=sess_ord):
        placed = asyncio.run(alpaca.place_order(creds, {"mode": "paper"}, symbol="NVDA", side="buy", qty=5))
        assert placed["order_id"] == "ord-99"
        assert placed["symbol"] == "NVDA"


def test_longport_signing_and_qmt_bridge():
    assert normalize_longport_symbol("00700.HK") == "700.HK"
    assert normalize_longport_symbol("NVDA") == "NVDA.US"
    sig = sign_longport_request("GET", "/v1/asset/account", "", "", "1733000000.0", "AK", "AS", "AT")
    assert sig.startswith("HMAC-SHA256 SignedHeaders=")

    lp = LongPortProvider()
    lp_creds = {"app_key": "AK", "app_secret": "AS", "access_token": "AT"}
    sess_lp = _mock_aiohttp_response(200, {"code": 0, "data": {"order_id": "lp-1"}})
    with patch("app.services.providers.categories.cex.longport.aiohttp.ClientSession", return_value=sess_lp):
        res_lp = asyncio.run(lp.place_order(lp_creds, {}, symbol="00700.HK", side="buy", qty=100))
        assert res_lp["symbol"] == "700.HK"
        assert res_lp["order_id"] == "lp-1"

    qmt = QMTBridgeProvider()
    sess_qmt = _mock_aiohttp_response(200, {"order_id": "qmt-7", "status": "submitted"})
    with patch("app.services.providers.categories.cex.qmt_bridge.aiohttp.ClientSession", return_value=sess_qmt):
        res_qmt = asyncio.run(qmt.place_order({"bridge_token": "tok"}, {"base_url": "http://127.0.0.1:18810"}, symbol="600519.SH", side="buy", qty=100, limit_price=1680.0))
        assert res_qmt["order_id"] == "qmt-7"


def test_broker_execution_router_market_routing_and_firewall(client):
    r1 = client.post("/api/admin/providers", json={
        "category": "cex", "provider_name": "alpaca", "enabled": True, "priority": 90,
        "credentials": {"api_key": "PK1", "api_secret": "PS1"}, "config": {"mode": "paper"},
    })
    assert r1.status_code == 201
    r2 = client.post("/api/admin/providers", json={
        "category": "cex", "provider_name": "longport", "enabled": True, "priority": 80,
        "credentials": {"app_key": "AK", "app_secret": "AS", "access_token": "AT"}, "config": {"region": "hk"},
    })
    assert r2.status_code == 201
    r3 = client.post("/api/admin/providers", json={
        "category": "cex", "provider_name": "qmt_bridge", "enabled": True, "priority": 70,
        "config": {"base_url": "http://127.0.0.1:18810", "account_id": "888001"},
    })
    assert r3.status_code == 201

    st = client.get("/api/v2/brokers/status")
    assert st.status_code == 200
    routes = st.json()["market_routes"]
    assert routes["us_stock"]["provider_name"] == "alpaca"
    assert routes["hk_stock"]["provider_name"] == "longport"
    assert routes["a_share"]["provider_name"] == "qmt_bridge"

    # D24: no publisher records a broker account's realized PnL anywhere in the platform,
    # so nothing has ever measured its loss budget. Refusing every order there would make
    # broker accounts unusable while advertising a protection that never existed — entries
    # are allowed and the guards are reported as unmeasurable instead.
    sess_probe = _mock_aiohttp_response(200, {"id": "alp-ord-0", "status": "accepted"})
    with patch("app.services.providers.categories.cex.alpaca.aiohttp.ClientSession", return_value=sess_probe):
        unrecorded = client.post("/api/v2/brokers/orders", json={"symbol": "NVDA", "side": "buy", "qty": 1})
    assert unrecorded.status_code == 200

    # A publisher that exists and went blind is the opposite case and must still refuse:
    # a stale snapshot proves the guard could measure once and stopped.
    asyncio.run(
        AccountRiskFirewall()._save_state("default", {
            "daily_pnl": 0.0, "weekly_pnl": 0.0, "consecutive_losses": 0,
            "equity": 100_000.0, "as_of": 0.0,
        })
    )
    stale = client.post("/api/v2/brokers/orders", json={"symbol": "NVDA", "side": "buy", "qty": 1})
    assert stale.status_code == 423
    assert "risk_state_stale" in stale.text

    # Once the sync loop publishes equity + realized PnL, entries are allowed again.
    asyncio.run(
        AccountRiskFirewall().publish_realized_state(
            "default", daily_pnl=0.0, weekly_pnl=0.0, consecutive_losses=0, equity=100_000.0
        )
    )

    # Place orders via unified broker router (mock HTTP calls inside adapters)
    sess_a = _mock_aiohttp_response(200, {"id": "alp-ord-1", "symbol": "NVDA", "side": "buy", "type": "market", "qty": "2", "status": "accepted"})
    with patch("app.services.providers.categories.cex.alpaca.aiohttp.ClientSession", return_value=sess_a):
        res = client.post("/api/v2/brokers/orders", json={"symbol": "NVDA", "side": "buy", "qty": 2})
        assert res.status_code == 200
        assert res.json()["provider"] == "alpaca"

    sess_q = _mock_aiohttp_response(200, {"order_id": "qmt-ord-2", "status": "submitted"})
    with patch("app.services.providers.categories.cex.qmt_bridge.aiohttp.ClientSession", return_value=sess_q):
        res_cn = client.post("/api/v2/brokers/orders", json={"symbol": "600519.SH", "side": "buy", "qty": 100, "order_type": "limit", "limit_price": 1650.0})
        assert res_cn.status_code == 200
        assert res_cn.json()["provider"] == "qmt_bridge"

    # Firewall blocks broker entries cleanly (HTTP 423)
    AccountRiskFirewall.activate_manual_block("emergency_stop_test")
    try:
        blocked = client.post("/api/v2/brokers/orders", json={"symbol": "NVDA", "side": "buy", "qty": 1})
        assert blocked.status_code == 423
    finally:
        AccountRiskFirewall.deactivate_manual_block()


def test_websocket_market_ticks_broadcast():
    mgr = ConnectionManager()
    ws = MagicMock()
    ws.accept = AsyncMock()
    ws.send_text = AsyncMock()

    async def _run():
        await mgr.connect(ws, tenant_id=1)
        await mgr.subscribe(ws, ["market_ticks"])
        assert mgr.subscriber_count("market_ticks") == 1
        with patch("app.routers.websocket.manager", mgr):
            await broadcast_market_ticks(
                [{"symbol": "BTC/USDT", "price": 97500.5, "change_24h_pct": 2.1, "quote_volume_24h": 1e9, "market_id": "crypto", "ts": 1733000000}],
                source_mode="live_exchange",
            )
    asyncio.run(_run())
    ws.send_text.assert_awaited_once()
    sent = ws.send_text.call_args.args[0]
    assert "market_ticks" in sent
    assert "97500.5" in sent


def test_subscribe_sends_cached_quote_snapshot():
    """A fresh subscriber must not wait a whole poll cycle for its first quote.

    Before: the UI reported "no quote" for ~30 s after load while the order book,
    candles and ticker tape already had live data — the socket only started
    receiving ticks at the poller's next push.
    """
    from app.services.providers.realtime.ticker_cache import ticker_cache

    saved = dict(ticker_cache._data)
    try:
        ticker_cache.set("BTC/USDT", {
            "last": 97500.5, "bid": 97499.0, "ask": 97501.0,
            "change_pct": 2.1, "volume": 1e9, "ts": 1733000000000,
        })
        # No usable price: must be dropped rather than sent as a 0.
        ticker_cache.set("BAD/USDT", {"last": 0, "change_pct": 0, "volume": 0, "ts": 1733000000000})

        ws = MagicMock()
        ws.send_text = AsyncMock()
        asyncio.run(send_market_tick_snapshot(ws))

        ws.send_text.assert_awaited_once()
        msg = json.loads(ws.send_text.call_args.args[0])
        assert msg["channel"] == "market_ticks"
        assert msg["data"]["source_mode"] == "cache_snapshot"
        ticks = msg["data"]["ticks"]
        assert set(ticks) == {"BTC/USDT"}
        assert ticks["BTC/USDT"]["price"] == 97500.5
        # The exchange ts travels with the tick so a stale cache is still judged stale.
        assert ticks["BTC/USDT"]["ts"] == 1733000000000
        assert ticks["BTC/USDT"]["change_24h_pct"] == 2.1
        assert ticks["BTC/USDT"]["volume"] == 1e9
    finally:
        ticker_cache._data = saved

    # A record that carries only a price has no 24h statistics: unknown, never a measured 0.
    ticker_cache.set_price("SOL/USDT", 180.0, ts=1733000000000)
    try:
        ws_bare = MagicMock()
        ws_bare.send_text = AsyncMock()
        asyncio.run(send_market_tick_snapshot(ws_bare))
        bare = json.loads(ws_bare.send_text.call_args.args[0])["data"]["ticks"]["SOL/USDT"]
        assert bare["price"] == 180.0
        assert bare["change_24h_pct"] is None
        assert bare["volume"] is None
    finally:
        ticker_cache._data.pop("SOL/USDT", None)

    ws_empty = MagicMock()
    ws_empty.send_text = AsyncMock()
    asyncio.run(send_market_tick_snapshot(ws_empty))
    ws_empty.send_text.assert_not_awaited()


def test_bulk_import_equity_brokers(client):
    res = client.post(
        "/api/admin/providers/bulk-import",
        json={
            "raw_text": (
                "ALPACA_API_KEY=PK_BULK\n"
                "ALPACA_API_SECRET=PS_BULK\n"
                "LONGPORT_APP_KEY=L_KEY\n"
                "LONGPORT_APP_SECRET=L_SEC\n"
                "LONGPORT_ACCESS_TOKEN=L_TOK\n"
                "QMT_BRIDGE_TOKEN=QMT_TOK\n"
            )
        },
    )
    assert res.status_code == 200
    provs = {item["provider_name"] for item in res.json()["imported"]}
    assert {"alpaca", "longport", "qmt_bridge"}.issubset(provs)


# ── A6: LongPort must not fabricate a $0.00 unrealized PnL ────────────

def test_longport_list_positions_reports_unknown_price_as_none():
    """LongPort /v1/asset/stock stock_info has no last price / P&L / market value.

    Before: current_price echoed cost_price and unrealized_pnl / market_value were
    hardcoded 0.0, so a losing position rendered as a legitimate-looking "+$0.00".
    """
    lp = LongPortProvider()
    creds = {"app_key": "AK", "app_secret": "AS", "access_token": "AT"}
    payload = {
        "code": 0,
        "data": {
            "list": [
                {
                    "account_channel": "lb",
                    "stock_info": [
                        {
                            "symbol": "700.HK",
                            "symbol_name": "TENCENT",
                            "currency": "HKD",
                            "market": "HK",
                            "quantity": "100",
                            "available_quantity": "100",
                            "cost_price": "380.5",
                            "init_quantity": "100",
                        }
                    ],
                }
            ]
        },
    }
    sess = _mock_aiohttp_response(200, payload)
    with patch("app.services.providers.categories.cex.longport.aiohttp.ClientSession", return_value=sess):
        positions = asyncio.run(lp.list_positions(creds, {}))

    assert len(positions) == 1
    p = positions[0]
    assert p["symbol"] == "700.HK"
    assert p["qty"] == 100.0
    assert p["avg_entry_price"] == 380.5
    # Unknown, not zero.
    assert p["current_price"] is None
    assert p["unrealized_pnl"] is None
    assert p["market_value"] is None


def test_longport_list_positions_empty_payload():
    lp = LongPortProvider()
    creds = {"app_key": "AK", "app_secret": "AS", "access_token": "AT"}
    sess = _mock_aiohttp_response(200, {"code": 0, "data": {"list": []}})
    with patch("app.services.providers.categories.cex.longport.aiohttp.ClientSession", return_value=sess):
        assert asyncio.run(lp.list_positions(creds, {})) == []

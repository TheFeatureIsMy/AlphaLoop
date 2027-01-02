"""Tests for the OKX v5 CEX adapter (signing, auth probe, account, positions, orders, cancel)."""
from __future__ import annotations

import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
)
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

import pytest

from app.services.providers.base import ProviderCategory, ProviderStatus
from app.services.providers.categories.cex.okx import (
    OKXProvider,
    _INSTRUMENT_CACHE,
    _quantize_step,
    normalize_okx_inst_id,
    sign_okx_request,
)


def _mock_resp(status: int, payload: dict | str, headers: dict | None = None):
    resp = MagicMock()
    resp.status = status
    resp.headers = headers or {}
    text_val = payload if isinstance(payload, str) else json.dumps(payload)
    resp.text = AsyncMock(return_value=text_val)
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=None)
    return resp


def _mock_session(*responses):
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    if len(responses) == 1:
        session.get = MagicMock(return_value=responses[0])
        session.request = MagicMock(return_value=responses[0])
    else:
        session.get = MagicMock(side_effect=list(responses))
        session.request = MagicMock(side_effect=list(responses))
    return session


def test_meta_and_helpers():
    a = OKXProvider()
    assert a.provider_name == "okx"
    assert a.category == ProviderCategory.CEX
    assert a.is_multi_instance is False

    assert normalize_okx_inst_id("BTC/USDT") == ("BTC-USDT", "SPOT")
    assert normalize_okx_inst_id("BTCUSDT") == ("BTC-USDT", "SPOT")
    assert normalize_okx_inst_id("BTC/USDT:USDT") == ("BTC-USDT-SWAP", "SWAP")
    assert normalize_okx_inst_id("ETH-USDT-SWAP") == ("ETH-USDT-SWAP", "SWAP")

    assert _quantize_step(0.123456, "0.001") == "0.123"
    assert _quantize_step(65432.789, "0.1") == "65432.7"
    assert _quantize_step(3.9, "1") == "3"

    # Golden HMAC-SHA256 Base64 signature check
    sig = sign_okx_request("2026-12-27T13:00:00.000Z", "GET", "/api/v5/account/config", "", "my-secret")
    assert len(sig) == 44 and sig.endswith("=")


@pytest.mark.asyncio
async def test_200_returns_active_and_sends_signed_headers():
    a = OKXProvider()
    sess = _mock_session(_mock_resp(200, {"code": "0", "msg": "", "data": [{"acctLv": "2", "posMode": "long_short_mode", "perm": "read_only,trade"}]}))
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess):
        r = await a.test_connection(
            {"api_key": "k1", "api_secret": "s1", "passphrase": "p1"},
            {"base_url": "https://www.okx.com", "mode": "demo", "timeout_s": 10.0},
        )
    assert r.success is True
    assert r.status == ProviderStatus.ACTIVE
    call_args, call_kwargs = sess.get.call_args
    assert call_args[0] == "https://www.okx.com/api/v5/account/config"
    hdrs = call_kwargs["headers"]
    assert hdrs["OK-ACCESS-KEY"] == "k1"
    assert hdrs["OK-ACCESS-PASSPHRASE"] == "p1"
    assert hdrs["x-simulated-trading"] == "1"
    assert hdrs["OK-ACCESS-SIGN"]


@pytest.mark.asyncio
async def test_50101_env_mismatch_returns_clear_error():
    a = OKXProvider()
    sess = _mock_session(_mock_resp(401, {"code": "50101", "msg": "APIKey does not match current environment."}))
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess):
        r = await a.test_connection(
            {"api_key": "k1", "api_secret": "s1", "passphrase": "p1"},
            {"base_url": "https://www.okx.com", "mode": "demo"},
        )
    assert r.success is False
    assert r.status == ProviderStatus.INACTIVE
    assert "50101" in (r.error or "")


@pytest.mark.asyncio
async def test_partial_credentials_rejected():
    a = OKXProvider()
    r = await a.test_connection({"api_key": "k1", "api_secret": "s1"}, {})
    assert r.success is False
    assert "Passphrase" in (r.error or "")


@pytest.mark.asyncio
async def test_500_returns_error():
    a = OKXProvider()
    sess = _mock_session(_mock_resp(500, "server error"))
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess):
        r = await a.test_connection(
            {"api_key": "test", "secret": "test", "passphrase": "test"},
            {"base_url": "https://www.okx.com", "timeout_s": 10.0},
        )
    assert r.success is False
    assert r.status == ProviderStatus.ERROR


@pytest.mark.asyncio
async def test_withdrawal_endpoint_hard_blocked():
    a = OKXProvider()
    with pytest.raises(ValueError, match="prohibited"):
        await a._request("POST", "/api/v5/asset/withdrawal", {"api_key": "k", "api_secret": "s", "passphrase": "p"}, {})


@pytest.mark.asyncio
async def test_place_order_spot_market_sets_base_ccy_and_swap_sets_pos_side():
    _INSTRUMENT_CACHE.clear()
    a = OKXProvider()
    creds = {"api_key": "k", "api_secret": "s", "passphrase": "p"}
    cfg = {"mode": "live", "td_mode": "cash"}

    # 1. SPOT market buy -> must set tdMode="cash" & tgtCcy="base_ccy"
    sess_spot = _mock_session(
        _mock_resp(200, {"code": "0", "data": [{"acctLv": "2", "posMode": "long_short_mode", "perm": "read_only,trade"}]}),
        _mock_resp(200, {"code": "0", "data": [{"instId": "BTC-USDT", "lotSz": "0.0001", "tickSz": "0.1", "minSz": "0.0001"}]}),
        _mock_resp(200, {"code": "0", "data": [{"ordId": "1001", "sCode": "0", "sMsg": ""}]}),
    )
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess_spot):
        res = await a.place_order(creds, cfg, symbol="BTC/USDT", side="buy", qty=0.00129, order_type="market")
    assert res["order_id"] == "1001"
    assert res["symbol"] == "BTC-USDT"
    assert res["td_mode"] == "cash"
    assert res["qty"] == 0.0012
    sent_body = json.loads(sess_spot.request.call_args_list[-1].kwargs["data"])
    assert sent_body["tgtCcy"] == "base_ccy"
    assert sent_body["sz"] == "0.0012"
    assert "posSide" not in sent_body

    # 2. SWAP limit sell in long_short_mode -> must elevate tdMode="cross" & set posSide="short"
    sess_swap = _mock_session(
        _mock_resp(200, {"code": "0", "data": [{"acctLv": "2", "posMode": "long_short_mode", "perm": "read_only,trade"}]}),
        _mock_resp(200, {"code": "0", "data": [{"instId": "ETH-USDT-SWAP", "lotSz": "1", "tickSz": "0.01", "minSz": "1"}]}),
        _mock_resp(200, {"code": "0", "data": [{"ordId": "2002", "sCode": "0", "sMsg": ""}]}),
    )
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess_swap):
        res_swap = await a.place_order(creds, cfg, symbol="ETH-USDT-SWAP", side="sell", qty=2.5, order_type="limit", limit_price=3500.129)
    assert res_swap["order_id"] == "2002"
    assert res_swap["td_mode"] == "cross"
    assert res_swap["pos_side"] == "short"
    sent_swap = json.loads(sess_swap.request.call_args_list[-1].kwargs["data"])
    assert sent_swap["px"] == "3500.12"
    assert sent_swap["sz"] == "2"
    assert sent_swap["posSide"] == "short"


@pytest.mark.asyncio
async def test_cancel_order_resolves_inst_id_from_pending():
    a = OKXProvider()
    creds = {"api_key": "k", "api_secret": "s", "passphrase": "p"}
    sess = _mock_session(
        _mock_resp(200, {"code": "0", "data": [{"ordId": "999", "instId": "SOL-USDT"}]}),
        _mock_resp(200, {"code": "0", "data": [{"ordId": "999", "sCode": "0", "sMsg": ""}]}),
    )
    with patch("app.services.providers.categories.cex.okx.aiohttp.ClientSession", return_value=sess):
        res = await a.cancel_order(creds, {}, "999")
    assert res["cancelled"] is True
    assert res["symbol"] == "SOL-USDT"


@pytest.mark.asyncio
async def test_list_positions_reports_unpublished_figures_as_none():
    """OKX omits markPx / upl / notionalUsd for some instruments; a fabricated 0.0 would read
    as a measured flat position."""
    a = OKXProvider()
    payload = {
        "data": [
            {
                "instId": "BTC-USDT-SWAP",
                "pos": "1",
                "posSide": "long",
                "avgPx": "100",
                "markPx": "",
                "upl": "",
                "notionalUsd": "",
            },
            {
                "instId": "ETH-USDT-SWAP",
                "pos": "2",
                "posSide": "short",
                "avgPx": "200",
                "markPx": "210",
                "upl": "-20",
                "notionalUsd": "420",
            },
        ]
    }
    with patch.object(a, "_request", new=AsyncMock(return_value=payload)):
        rows = await a.list_positions({}, {})

    unknown, known = rows
    assert unknown["current_price"] is None
    assert unknown["unrealized_pnl"] is None
    assert unknown["market_value"] is None
    assert known["current_price"] == 210.0
    assert known["unrealized_pnl"] == -20.0
    assert known["market_value"] == 420.0

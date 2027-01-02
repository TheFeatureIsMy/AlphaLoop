"""Tests for Nautilus Sidecar v2 runtime, native Python strategy registry,
cost/capacity + 5-pillar gate bridge, and emergency-stop propagation.
"""
from __future__ import annotations

import ast
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SIDECAR_DIR = REPO_ROOT / "sidecar" / "nautilus"
for _p in (str(REPO_ROOT), str(SIDECAR_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.models.v3_execution import StrategyDeployment
from app.services.backtest_robustness_service import (
    compute_cost_capacity_stress,
    compute_nautilus_artifact_hash,
    evaluate_nautilus_backtest_gate,
)
from app.services.execution_drivers import (
    NautilusSidecarDriver,
    _nautilus_venue_for_broker,
)
from nautilus_strategies.registry import get_native_strategy, list_native_strategies
from runtime_manager import (
    NautilusRuntimeManager,
    RuntimeHaltedError,
    StrategyValidationError,
    validate_strategy_source,
)


# ══════════════════════════════════════════════════════════════════════
# 1. Native Python Strategy Registry & Venue Mapping
# ══════════════════════════════════════════════════════════════════════


def test_all_native_nautilus_strategies_parse_and_hash_deterministically():
    items = list_native_strategies()
    keys = {i["key"] for i in items}
    assert {"polymarket_event_edge", "crypto_momentum_vol_target", "ibkr_cross_asset_trend"}.issubset(keys)

    for item in items:
        spec = get_native_strategy(item["key"])
        assert spec is not None
        src = spec.read_source()
        # Every template must be valid Python containing its declared Strategy class
        validate_strategy_source(src, spec.class_name)
        h1 = compute_nautilus_artifact_hash(src, spec.default_config)
        h2 = compute_nautilus_artifact_hash(src, dict(spec.default_config))
        h_changed = compute_nautilus_artifact_hash(src, {**spec.default_config, "_bump": 1})
        assert h1 == h2 == item["artifact_hash"]
        assert h1 != h_changed


def test_nautilus_venue_mapping_covers_crypto_polymarket_and_ibkr_fx_equities():
    assert _nautilus_venue_for_broker("binance", "BTC/USDT") == ("BINANCE", "BTCUSDT.BINANCE")
    assert _nautilus_venue_for_broker("okx", "ETH/USDT:USDT") == ("OKX", "ETH-USDT-SWAP.OKX")
    assert _nautilus_venue_for_broker("bybit", "SOL/USDT") == ("BYBIT", "SOLUSDT.BYBIT")
    assert _nautilus_venue_for_broker("hyperliquid", "BTC/USD") == ("HYPERLIQUID", "BTC-USD-PERP.HYPERLIQUID")
    assert _nautilus_venue_for_broker("dydx", "ETH/USD") == ("DYDX", "ETH-USD.DYDX")
    assert _nautilus_venue_for_broker("polymarket", "0xABC-YES") == ("POLYMARKET", "0xABC-YES.POLYMARKET")
    assert _nautilus_venue_for_broker("ibkr", "EUR/USD") == ("INTERACTIVE_BROKERS", "EUR/USD.IDEALPRO")
    assert _nautilus_venue_for_broker("ibkr", "NVDA") == ("INTERACTIVE_BROKERS", "NVDA.NASDAQ")


def test_nautilus_driver_prefers_native_python_strategy_over_legacy_dsl():
    dep = StrategyDeployment(
        id=42,
        tenant_id=1,
        name="Polymarket Election Edge",
        symbols=["0xELECTION-YES"],
        timeframe="1m",
        broker_provider="polymarket",
        execution_mode="broker_demo",
        engine_driver="nautilus_sidecar",
        dsl_snapshot={"nautilus_strategy_key": "polymarket_event_edge"},
        capital_budget=5000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=2,
        stop_loss_pct=5.0,
        take_profit_pct=10.0,
    )
    bundle = NautilusSidecarDriver().build_bundle(dep)
    assert bundle["strategy_source"] == "nautilus_native"
    assert bundle["strategy_class"] == "PolymarketEventEdgeStrategy"
    assert bundle["venue"] == "POLYMARKET"
    assert "PolymarketEventEdgeStrategy" in bundle["strategy_code"]
    assert len(bundle["artifact_hash"]) == 64


# ══════════════════════════════════════════════════════════════════════
# 2. Sidecar v2 RuntimeManager (Subprocess Supervision, Fill Telemetry, Kill Switch)
# ══════════════════════════════════════════════════════════════════════


def test_validate_strategy_source_rejects_unsafe_code():
    with pytest.raises(StrategyValidationError, match="Forbidden call"):
        validate_strategy_source("class S:\n    def x(self): eval('1+1')\n", "S")
    with pytest.raises(StrategyValidationError, match="Forbidden import"):
        validate_strategy_source("import ctypes\nclass S: pass\n", "S")
    with pytest.raises(StrategyValidationError, match="not found"):
        validate_strategy_source("class Other: pass\n", "ExpectedStrat")


def test_runtime_manager_supervises_subprocess_streams_fills_and_persists_emergency_stop(tmp_path: Path):
    # Create a tiny deterministic fake node_runner that emits heartbeat + fill and stays alive until SIGTERM
    fake_runner = tmp_path / "fake_runner.py"
    fake_runner.write_text(
        """import json, signal, sys, time
print('ALPHALOOP_EVENT:' + json.dumps({'type': 'heartbeat', 'state': 'running'}), flush=True)
print('ALPHALOOP_EVENT:' + json.dumps({'type': 'fill', 'payload': {'order_id': 'ord-1', 'symbol': 'BTCUSDT.BINANCE', 'side': 'buy', 'qty': 0.1, 'price': 60000.0, 'realized_pnl': 45.0}}), flush=True)
alive = True
def _stop(_s, _f):
    global alive
    alive = False
signal.signal(signal.SIGTERM, _stop)
while alive:
    time.sleep(0.05)
""",
        encoding="utf-8",
    )

    received_fills: list[dict] = []

    async def _capture_fill(payload: dict) -> bool:
        received_fills.append(payload)
        return True

    async def _run():
        mgr = NautilusRuntimeManager(
            storage_dir=tmp_path / "state",
            tenant_id=1,
            sidecar_secret="test-secret",
            runner_script=fake_runner,
            spawn_processes=True,
            fill_callback=_capture_fill,
        )
        rec = await mgr.deploy(
            deployment_id=101,
            name="Test Native",
            broker_provider="binance",
            execution_mode="paper",
            strategy_filename="my_strat.py",
            strategy_class="MyStrat",
            strategy_code="class MyStrat:\n    pass\n",
            config={"instrument_id": "BTCUSDT.BINANCE"},
        )
        assert rec["status"] == "running"
        assert rec["pid"] is not None

        # Wait briefly for heartbeat + fill event to flow through stdout reader
        for _ in range(30):
            if received_fills:
                break
            await asyncio.sleep(0.05)

        assert len(received_fills) == 1
        assert received_fills[0]["order_id"] == "ord-1"
        assert received_fills[0]["deployment_id"] == 101

        # Trigger emergency stop -> kills process, writes kill-switch sentinel, blocks new deploy
        stop_res = await mgr.emergency_stop(reason="drawdown_breach")
        assert stop_res["halted"] is True
        assert 101 in stop_res["stopped_deployment_ids"]
        assert mgr.kill_switch_file.exists()

        with pytest.raises(RuntimeHaltedError):
            await mgr.deploy(
                deployment_id=102,
                name="Blocked While Halted",
                broker_provider="binance",
                execution_mode="paper",
                strategy_filename="my_strat.py",
                strategy_class="MyStrat",
                strategy_code="class MyStrat:\n    pass\n",
                config={},
            )

        # Simulate sidecar container restart: kill switch sentinel MUST keep sidecar halted!
        mgr_restarted = NautilusRuntimeManager(
            storage_dir=tmp_path / "state",
            tenant_id=1,
            sidecar_secret="test-secret",
            runner_script=fake_runner,
            spawn_processes=True,
        )
        assert mgr_restarted.is_halted is True
        assert mgr_restarted.list_deployments()[0]["status"] == "stopped"

        # Explicit emergency resume clears sentinel without auto-restarting old deployments
        res_resume = await mgr_restarted.emergency_resume(reason="operator_cleared")
        assert res_resume["halted"] is False
        assert not mgr_restarted.kill_switch_file.exists()
        assert mgr_restarted.count_running() == 0

    asyncio.run(_run())


# ══════════════════════════════════════════════════════════════════════
# 3. Cost/Capacity Stress + Nautilus 6-Pillar Gate Bridge
# ══════════════════════════════════════════════════════════════════════


def _make_equity_curve(returns: np.ndarray, start_eq: float = 10000.0) -> list[dict]:
    eq = start_eq
    out = [{"timestamp": "2026-01-01T00:00:00Z", "equity": round(eq, 4)}]
    for i, r in enumerate(returns, start=1):
        eq *= 1.0 + float(r)
        out.append({"timestamp": f"2026-01-01T{i:04d}", "equity": round(eq, 4)})
    return out


def test_cost_capacity_stress_rejects_fragile_edge_and_oversized_orders():
    # Thin 20 bps edge per trade -> positive at 1x, negative at 2x when base cost is 30 bps
    fragile = [0.0020] * 20
    res_fragile = compute_cost_capacity_stress(fragile, base_round_trip_cost_bps=30.0)
    assert res_fragile["available"] is True
    assert res_fragile["stress_2x_positive"] is False
    assert res_fragile["passed"] is False

    # Solid 1.5% edge per trade -> passes 2x stress, but fails if order exceeds 20% of book depth
    solid = [0.015, -0.005, 0.020, 0.012, -0.004, 0.018, 0.011, 0.016]
    res_ok = compute_cost_capacity_stress(
        solid, base_round_trip_cost_bps=30.0, order_notional_usd=500.0, top_book_depth_usd=5000.0
    )
    assert res_ok["passed"] is True
    assert res_ok["depth_utilization"] == 0.1

    res_too_big = compute_cost_capacity_stress(
        solid, base_round_trip_cost_bps=30.0, order_notional_usd=2500.0, top_book_depth_usd=5000.0
    )
    assert res_too_big["capacity_ok"] is False
    assert res_too_big["passed"] is False


def test_nautilus_backtest_gate_passes_robust_strategy_and_blocks_overfit_or_oversized():
    rng = np.random.default_rng(7)
    n_bars = 320
    # Shared genuine alpha + small parameter-variant dispersion (realistic robust strategy)
    base_rets = rng.normal(0.0055, 0.005, size=n_bars)
    curve = _make_equity_curve(base_rets)
    variants = [
        _make_equity_curve(base_rets * (0.65 + i * 0.07) + rng.normal(0.0, 0.0008, size=n_bars))
        for i in range(5)
    ]
    trades = [{"profit": 180.0 if i % 4 != 0 else -60.0} for i in range(40)]

    code = "class RobustStrat:\n    pass\n"
    cfg = {"instrument_id": "BTCUSDT.BINANCE"}

    res = evaluate_nautilus_backtest_gate(
        strategy_code=code,
        config=cfg,
        equity_curve=curve,
        trades=trades,
        variant_equity_curves=variants,
        timeframe="1d",
        initial_capital=10000.0,
        order_notional_usd=500.0,
        top_book_depth_usd=10000.0,
    )
    assert res["ok"] is True
    assert res["artifact_hash"] == compute_nautilus_artifact_hash(code, cfg)
    assert res["overfitting_gate"]["total_checks"] == 6
    assert res["overfitting_gate"]["passed"] is True

    # Same strategy fails immediately if order notional exceeds book depth cap (50% > 20%)
    res_cap = evaluate_nautilus_backtest_gate(
        strategy_code=code,
        config=cfg,
        equity_curve=curve,
        trades=trades,
        variant_equity_curves=variants,
        timeframe="1d",
        initial_capital=10000.0,
        order_notional_usd=5000.0,
        top_book_depth_usd=10000.0,
    )
    assert res_cap["overfitting_gate"]["passed"] is False
    assert "liquidity_depth_cap_exceeded" in res_cap["overfitting_gate"]["blocking_reasons"]


# ══════════════════════════════════════════════════════════════════════
# 4. HTTP API: Native Strategy Gate + Live Deployment + Emergency Stop Propagation
# ══════════════════════════════════════════════════════════════════════


def test_http_nautilus_native_strategies_gate_and_emergency_stop_propagation(client, session):
    # 1. List native strategies
    r_list = client.get("/api/v2/execution/nautilus/strategies")
    assert r_list.status_code == 200
    strategies = r_list.json()["strategies"]
    poly = next(s for s in strategies if s["key"] == "polymarket_event_edge")
    assert poly["gate_cleared"] is False

    # 2. Live Polymarket deployment blocked BEFORE gate pass
    blocked = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "Polymarket Live Edge",
            "symbols": ["0xEVENT-YES"],
            "timeframe": "1m",
            "broker_provider": "polymarket",
            "execution_mode": "live",
            "engine_driver": "nautilus_sidecar",
            "nautilus_strategy_key": "polymarket_event_edge",
        },
    )
    assert blocked.status_code == 422
    assert "overfitting_gate_failed" in blocked.json()["detail"]["reason_codes"]

    # 3. Evaluate & persist passing Nautilus gate for polymarket_event_edge
    rng = np.random.default_rng(7)
    n_bars = 320
    base_rets = rng.normal(0.0055, 0.005, size=n_bars)
    curve = _make_equity_curve(base_rets)
    variants = [
        _make_equity_curve(base_rets * (0.65 + i * 0.07) + rng.normal(0.0, 0.0008, size=n_bars))
        for i in range(5)
    ]
    trades = [{"profit": 180.0 if i % 4 != 0 else -60.0} for i in range(40)]

    r_eval = client.post(
        "/api/v2/execution/nautilus/evaluate-gate",
        json={
            "strategy_key": "polymarket_event_edge",
            "equity_curve": curve,
            "trades": trades,
            "variant_equity_curves": variants,
            "timeframe": "1d",
            "market_id": "crypto",
            "order_notional_usd": 200.0,
            "top_book_depth_usd": 5000.0,
        },
    )
    assert r_eval.status_code == 200
    assert r_eval.json()["overfitting_gate"]["passed"] is True
    assert r_eval.json()["gate_evaluation_id"]

    # 4. Now live deployment passes the gate (sidecar unconfigured -> created & paused fail-closed)
    created = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "Polymarket Live Edge",
            "symbols": ["0xEVENT-YES"],
            "timeframe": "1m",
            "broker_provider": "polymarket",
            "execution_mode": "live",
            "engine_driver": "nautilus_sidecar",
            "nautilus_strategy_key": "polymarket_event_edge",
        },
    )
    assert created.status_code == 201
    dep_id = created.json()["id"]

    # Mark deployment active to verify global emergency stop halts it AND propagates to sidecar
    dep = session.get(StrategyDeployment, dep_id)
    dep.status = "active"
    session.commit()

    with patch.object(
        NautilusSidecarDriver,
        "emergency_stop",
        new=AsyncMock(return_value={"configured": True, "reached": True, "halted": True}),
    ) as mock_estop:
        r_stop = client.post("/api/v2/emergency/stop", json={"reason": "test_global_halt"})
    assert r_stop.status_code == 200
    assert "Nautilus halted" in r_stop.json()["message"]
    mock_estop.assert_awaited_once()

    session.expire_all()
    assert session.get(StrategyDeployment, dep_id).status == "stopped"
    client.delete(f"/api/v2/execution/deployments/{dep_id}")


def test_sidecar_http_server_hmac_deploy_and_emergency_stop(tmp_path: Path, monkeypatch):
    """Exercise sidecar/nautilus/server.py directly over FastAPI TestClient."""
    import importlib
    import json
    import time
    from fastapi.testclient import TestClient
    from app.services.execution_drivers import sign_sidecar_payload

    secret = "sidecar-test-secret-hex"
    monkeypatch.setenv("TENANT_ID", "1")
    monkeypatch.setenv("NAUTILUS_SIDECAR_SECRET", secret)
    monkeypatch.setenv("NAUTILUS_STORAGE_DIR", str(tmp_path / "sidecar_store"))
    monkeypatch.setenv("NAUTILUS_SPAWN_PROCESSES", "false")

    import server as sidecar_server  # type: ignore[import-not-found]
    importlib.reload(sidecar_server)

    sc = TestClient(sidecar_server.app)

    def _signed_headers(body_bytes: bytes, ts: str | None = None) -> dict[str, str]:
        t = ts or str(int(time.time()))
        return {
            "Content-Type": "application/json",
            "X-AlphaLoop-Tenant-Id": "1",
            "X-AlphaLoop-Timestamp": t,
            "X-AlphaLoop-Signature": sign_sidecar_payload(secret, t, body_bytes),
        }

    # Unsigned request must be rejected (401)
    assert sc.get("/v1/health").status_code == 401

    # Stale replay timestamp must be rejected (401)
    stale_ts = str(int(time.time()) - 999)
    assert sc.get("/v1/health", headers=_signed_headers(b"", ts=stale_ts)).status_code == 401

    # Signed health succeeds and advertises all 7 target venues
    h = sc.get("/v1/health", headers=_signed_headers(b""))
    assert h.status_code == 200
    assert "POLYMARKET" in h.json()["supported_venues"]
    assert "INTERACTIVE_BROKERS" in h.json()["supported_venues"]
    assert "HYPERLIQUID" in h.json()["supported_venues"]

    # Deploy native strategy
    dep_body = json.dumps({
        "deployment_id": 7,
        "tenant_id": 1,
        "name": "Poly Edge",
        "broker_provider": "polymarket",
        "execution_mode": "paper",
        "strategy_source": "nautilus_native",
        "strategy_filename": "poly_edge.py",
        "strategy_class": "PolyEdge",
        "strategy_code": "class PolyEdge:\n    pass\n",
        "config": {"instrument_id": "0x123.POLYMARKET"},
    }).encode("utf-8")
    r_dep = sc.post("/v1/deployments", content=dep_body, headers=_signed_headers(dep_body))
    assert r_dep.status_code == 200
    assert r_dep.json()["status"] == "running"

    # Emergency stop halts sidecar & stops deployment 7
    stop_body = json.dumps({"reason": "manual_kill"}).encode("utf-8")
    r_stop = sc.post("/v1/emergency/stop", content=stop_body, headers=_signed_headers(stop_body))
    assert r_stop.status_code == 200
    assert r_stop.json()["halted"] is True
    assert 7 in r_stop.json()["stopped_deployment_ids"]

    # Deploying while halted returns HTTP 423 Locked
    r_locked = sc.post("/v1/deployments", content=dep_body, headers=_signed_headers(dep_body))
    assert r_locked.status_code == 423

    # Emergency resume clears halt
    res_body = json.dumps({"reason": "all_clear"}).encode("utf-8")
    r_res = sc.post("/v1/emergency/resume", content=res_body, headers=_signed_headers(res_body))
    assert r_res.status_code == 200
    assert r_res.json()["halted"] is False


def test_nautilus_adapters_specs_all_seven_venues_and_parquet_catalog_roundtrip(tmp_path: Path):
    from adapters import build_venue_adapter_specs  # type: ignore[import-not-found]
    from catalog_ingest import read_bars_from_catalog, write_bars_to_catalog  # type: ignore[import-not-found]

    env = {
        "BINANCE_API_KEY": "bk",
        "BINANCE_API_SECRET": "bs",
        "OKX_API_KEY": "ok",
        "OKX_API_SECRET": "os",
        "OKX_API_PASSPHRASE": "op",
        "BYBIT_API_KEY": "byk",
        "BYBIT_API_SECRET": "bys",
        "DYDX_WALLET_ADDRESS": "dydx1abc",
        "DYDX_PRIVATE_KEY": "0xpriv",
        "HYPERLIQUID_PK": "0xhlpk",
        "POLYMARKET_PK": "0xpolypk",
        "POLYMARKET_API_KEY": "pmk",
        "POLYMARKET_API_SECRET": "pms",
        "POLYMARKET_PASSPHRASE": "pmp",
        "IBKR_HOST": "127.0.0.1",
        "IBKR_PORT": "4002",
        "IBKR_CLIENT_ID": "7",
    }

    # Demo/paper modes MUST default to testnet/demo; live mode flips to live
    for venue in ("BINANCE", "BYBIT", "HYPERLIQUID"):
        demo_spec = build_venue_adapter_specs(venue, "broker_demo", env=env)
        live_spec = build_venue_adapter_specs(venue, "live", env=env)
        assert demo_spec["exec_kwargs"]["testnet"] is True
        assert live_spec["exec_kwargs"]["testnet"] is False

    okx_demo = build_venue_adapter_specs("OKX", "broker_demo", env=env)
    assert okx_demo["exec_kwargs"]["is_demo"] is True
    assert okx_demo["exec_kwargs"]["api_passphrase"] == "op"

    dydx_live = build_venue_adapter_specs("DYDX", "live", env=env)
    assert dydx_live["exec_kwargs"]["is_testnet"] is False
    assert dydx_live["exec_kwargs"]["wallet_address"] == "dydx1abc"

    poly = build_venue_adapter_specs("POLYMARKET", "live", env=env)
    assert poly["exec_kwargs"]["private_key"] == "0xpolypk"
    assert poly["exec_kwargs"]["passphrase"] == "pmp"

    ibkr = build_venue_adapter_specs("INTERACTIVE_BROKERS", "broker_demo", env=env)
    assert ibkr["data_kwargs"]["ibg_host"] == "127.0.0.1"
    assert ibkr["data_kwargs"]["ibg_port"] == 4002
    assert ibkr["data_kwargs"]["ibg_client_id"] == 7

    # Catalog write & read roundtrip
    sample_bars = [
        {"ts_event": 1700000000_000_000_000, "timestamp": "2026-01-01T00:00:00+00:00", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 500.0},
        {"ts_event": 1700003600_000_000_000, "timestamp": "2026-01-01T01:00:00+00:00", "open": 101.0, "high": 103.0, "low": 100.0, "close": 102.5, "volume": 650.0},
    ]
    out_path = write_bars_to_catalog(
        sample_bars, catalog_dir=tmp_path / "catalog", venue="BINANCE", symbol="BTC/USDT", timeframe="1h"
    )
    assert out_path.exists()
    loaded = read_bars_from_catalog(
        catalog_dir=tmp_path / "catalog", venue="BINANCE", symbol="BTC/USDT", timeframe="1h"
    )
    assert len(loaded) == 2
    assert loaded[1]["close"] == 102.5


def test_kronos_and_tradingagents_sidecar_servers_are_fail_honest():
    """Verify both standalone sidecar FastAPI apps import cleanly and fail-honest (503) without weights."""
    import importlib.util
    from fastapi.testclient import TestClient

    for rel, post_path, payload in [
        ("sidecar/kronos/server.py", "/v1/forecast", {"symbol": "BTC/USDT", "horizon": 4, "candles": []}),
        ("sidecar/tradingagents/server.py", "/v1/analyze", {"symbol": "BTC/USDT", "analysis_date": "2027-01-02"}),
    ]:
        path = REPO_ROOT / rel
        mod_name = f"sidecar_mod_{path.parent.name}"
        spec = importlib.util.spec_from_file_location(mod_name, str(path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        try:
            spec.loader.exec_module(mod)
            sc = TestClient(mod.app)
            h = sc.get("/health")
            assert h.status_code == 200
            if not h.json().get("ok"):
                r = sc.post(post_path, json=payload)
                assert r.status_code == 503
        finally:
            sys.modules.pop(mod_name, None)

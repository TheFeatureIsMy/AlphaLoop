"""Tests for ECS ComputeCloudRunClient and graceful fallback in robustness/Qlib services."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd

from app.services.backtest_robustness_service import run_robustness_suite
from app.services.compute_client import ComputeCloudRunClient, serialize_candles_map
from app.services.factor_qlib import QlibAlpha158Engine


def _make_df(n: int = 90, base: float = 100.0, drift: float = 0.002) -> pd.DataFrame:
    dates = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(n)]
    prices = base * np.cumprod(1.0 + drift + 0.01 * np.sin(np.arange(n) / 4.0))
    return pd.DataFrame(
        {
            "open": prices * 0.995,
            "high": prices * 1.01,
            "low": prices * 0.99,
            "close": prices,
            "volume": np.linspace(1000, 2000, n),
        },
        index=pd.DatetimeIndex(dates),
    )


def test_serialize_candles_map_respects_limit():
    df = _make_df(100)
    out = serialize_candles_map({"BTC/USDT": df}, max_bars_per_symbol=30)
    assert len(out["BTC/USDT"]) == 30
    assert {"timestamp", "open", "high", "low", "close", "volume"} == set(out["BTC/USDT"][0].keys())


def test_client_disabled_returns_none_without_network():
    client = ComputeCloudRunClient(base_url="", secret="")
    assert client.is_enabled is False
    assert (
        client.run_robustness(
            dsl={},
            candles_map={"BTC/USDT": _make_df(40)},
            timeframe="1d",
            data_source_mode="test",
            initial_capital=10000.0,
            max_open_trades=2,
            fee=0.001,
            slippage_bps=5.0,
            is_ratio=0.7,
            stoploss_grid=[5.0],
            take_profit_grid=[10.0],
        )
        is None
    )


def test_client_retries_once_on_503_then_succeeds():
    client = ComputeCloudRunClient(base_url="https://compute.run.app", secret="sec-123")
    resp_503 = MagicMock(status_code=503)
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {"ok": True, "compute_backend": "cloud_run", "verdict": "ROBUST"}

    fake_http = MagicMock()
    fake_http.__enter__.return_value = fake_http
    fake_http.post.side_effect = [resp_503, resp_200]

    with patch("app.services.compute_client.httpx.Client", return_value=fake_http):
        res = client.run_robustness(
            dsl={},
            candles_map={"BTC/USDT": _make_df(40)},
            timeframe="1d",
            data_source_mode="test",
            initial_capital=10000.0,
            max_open_trades=2,
            fee=0.001,
            slippage_bps=5.0,
            is_ratio=0.7,
            stoploss_grid=[5.0],
            take_profit_grid=[10.0],
        )
    assert res is not None
    assert res["compute_backend"] == "cloud_run"
    assert fake_http.post.call_count == 2


def test_robustness_uses_cloud_run_when_enabled_and_falls_back_on_error():
    candles = {"BTC/USDT": _make_df(100)}
    dsl = {"timeframe": "1d", "symbols": ["BTC/USDT"], "risk": {"stoploss": -0.05}}

    fake_remote = {"ok": True, "compute_backend": "cloud_run", "verdict": "ROBUST"}
    with (
        patch("app.services.backtest_robustness_service.UniverseBacktestService.resolve_universe_candles", return_value=(candles, "test")),
        patch("app.services.backtest_robustness_service.compute_client", ComputeCloudRunClient(base_url="https://compute.run.app", secret="s")),
        patch.object(ComputeCloudRunClient, "run_robustness", return_value=fake_remote),
    ):
        res = run_robustness_suite(db=MagicMock(), dsl=dsl)
    assert res["compute_backend"] == "cloud_run"

    # When remote returns None (failure/timeout), falls back locally without raising
    with (
        patch("app.services.backtest_robustness_service.UniverseBacktestService.resolve_universe_candles", return_value=(candles, "test")),
        patch("app.services.backtest_robustness_service.compute_client", ComputeCloudRunClient(base_url="https://compute.run.app", secret="s")),
        patch.object(ComputeCloudRunClient, "run_robustness", return_value=None),
    ):
        res_local = run_robustness_suite(
            db=MagicMock(), dsl=dsl, stoploss_grid=[5.0], take_profit_grid=[10.0]
        )
    assert res_local["ok"] is True
    assert "compute_backend" not in res_local


def test_qlib_rank_uses_cloud_run_and_falls_back_locally():
    ohlcv = {
        sym: _make_df(80, base=100 + i * 20, drift=0.001 * (i - 2))
        for i, sym in enumerate(["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "AVAX/USDT"])
    }
    engine = QlibAlpha158Engine()
    remote_payload = {"status": "ok", "compute_backend": "cloud_run", "engine": "qlib_alpha158_lightgbm", "rankings": []}

    async def _run_remote():
        with (
            patch("app.services.factor_qlib.compute_client", ComputeCloudRunClient(base_url="https://compute.run.app", secret="s")),
            patch.object(ComputeCloudRunClient, "run_qlib_rank", new=AsyncMock(return_value=remote_payload)),
        ):
            return await engine.run_cross_sectional_rank(
                universe=list(ohlcv.keys()), ohlcv_override=ohlcv
            )

    res = asyncio.run(_run_remote())
    assert res["compute_backend"] == "cloud_run"

    async def _run_fallback():
        with (
            patch("app.services.factor_qlib.compute_client", ComputeCloudRunClient(base_url="https://compute.run.app", secret="s")),
            patch.object(ComputeCloudRunClient, "run_qlib_rank", new=AsyncMock(return_value=None)),
        ):
            return await engine.run_cross_sectional_rank(
                universe=list(ohlcv.keys()), ohlcv_override=ohlcv
            )

    res_local = asyncio.run(_run_fallback())
    assert res_local["status"] == "ok"
    assert len(res_local["rankings"]) == 5


def test_forecast_adapters_offload_to_cloud_run_when_local_ml_missing():
    from app.services.forecast_adapters import ChronosAdapter, TimesFMAdapter

    remote_fc = {
        "status": "ok",
        "model": "damped_holt_bootstrap",
        "compute_backend": "cloud_run",
        "confidence": 0.82,
        "points": [{"date": "2026-12-30T00:00:00+00:00", "value": 105.2}],
    }
    history = [100.0, 101.0, 102.5, 103.2, 104.0]

    async def _run():
        with (
            patch("app.services.forecast_adapters.compute_client", ComputeCloudRunClient(base_url="https://compute.run.app", secret="s")),
            patch.object(ComputeCloudRunClient, "run_forecast", new=AsyncMock(return_value=remote_fc)),
        ):
            r_tfm = await TimesFMAdapter().forecast(history, horizon=1)
            r_chr = await ChronosAdapter().forecast(history, horizon=1)
        return r_tfm, r_chr

    r_tfm, r_chr = asyncio.run(_run())
    assert r_tfm["status"] == "ok"
    assert r_tfm["compute_backend"] == "cloud_run"
    assert r_chr["status"] == "ok"
    assert r_chr["compute_backend"] == "cloud_run"

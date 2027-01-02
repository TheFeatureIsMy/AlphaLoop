"""Tests for P2 #6 (Kronos Forecast Adapter & Inference Queue) & P2 #7 (OpenBB AGPL Isolation & Two-Plane MCP)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.domain.inference import InferenceJob
from app.services.forecast_adapters import KronosAdapter, forecast_ensemble_compare
from app.services.mcp_tool_catalog import build_two_plane_mcp_catalog
from app.services.openbb_client import OpenBBClient


def _sample_candles(n: int = 30, base: float = 100.0) -> list[dict]:
    return [
        {
            "timestamp": f"2026-12-{i + 1:02d}T00:00:00Z",
            "open": base + i * 0.5,
            "high": base + i * 0.5 + 1.0,
            "low": base + i * 0.5 - 1.0,
            "close": base + i * 0.5 + 0.2,
            "volume": 10000.0,
        }
        for i in range(n)
    ]


# ══════════════════════════════════════════════════════════════════════
# 1. Kronos Financial Time-Series Forecast Adapter & Inference Queue
# ══════════════════════════════════════════════════════════════════════


def test_kronos_adapter_is_fail_honest_when_unconfigured(monkeypatch):
    monkeypatch.delenv("KRONOS_SERVICE_URL", raising=False)
    adapter = KronosAdapter()
    res = asyncio.run(adapter.forecast_ohlcv(_sample_candles(20), horizon=6))
    assert res["status"] == "unavailable"
    assert res["points"] == []


def test_kronos_adapter_http_sidecar_normalizes_bands_and_volatility_regime():
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "model": "kronos-base-v1",
        "points": [
            {"p10": 95.0, "p50": 115.0, "p90": 135.0},
            {"p10": 92.0, "p50": 116.0, "p90": 140.0},
        ],
    }

    with patch("app.services.forecast_adapters.httpx.AsyncClient.post", new=AsyncMock(return_value=mock_resp)):
        adapter = KronosAdapter(service_url="http://kronos:8920")
        res = asyncio.run(adapter.forecast_ohlcv(_sample_candles(20), horizon=2))

    assert res["status"] == "ok"
    assert res["signal_policy"] == "risk_scaling_and_visual_band_only"
    assert len(res["points"]) == 2
    for pt in res["points"]:
        assert pt["p10"] <= pt["p50"] <= pt["p90"]
    # Wide p10-p90 spread triggers EXTREME volatility alert and conservative risk scalar
    assert res["volatility_regime"] == "EXTREME"
    assert res["volatility_alert"] is True
    assert res["suggested_vol_risk_scalar"] == 0.25


def test_http_kronos_forecast_persists_inference_job(client, session):
    mock_forecast = {
        "status": "ok",
        "model": "kronos-base-v1",
        "signal_policy": "risk_scaling_and_visual_band_only",
        "points": [{"step": 1, "date": "2027-01-03T00:00:00+00:00", "value": 115.0, "p10": 110.0, "p50": 115.0, "p90": 120.0}],
        "confidence": 0.82,
        "predicted_volatility_pct": 3.4,
        "realized_volatility_pct": 2.9,
        "volatility_regime": "NORMAL",
        "suggested_vol_risk_scalar": 1.0,
        "volatility_alert": False,
    }
    with patch.object(KronosAdapter, "forecast_ohlcv", new=AsyncMock(return_value=mock_forecast)):
        r = client.post(
            "/api/inference/kronos-forecast",
            json={"symbol": "BTC/USDT", "timeframe": "1h", "horizon": 6, "candles": _sample_candles(20)},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["job_status"] == "completed"
    assert body["forecast"]["volatility_regime"] == "NORMAL"

    jobs = session.query(InferenceJob).filter(InferenceJob.model_name == "kronos").all()
    assert len(jobs) == 1
    assert jobs[0].status == "completed"


def test_ensemble_compare_exposes_all_three_models(monkeypatch):
    monkeypatch.delenv("KRONOS_SERVICE_URL", raising=False)
    res = asyncio.run(forecast_ensemble_compare([100.0 + i for i in range(15)], horizon=5))
    assert set(res["models"].keys()) == {"kronos", "timesfm", "chronos"}


# ══════════════════════════════════════════════════════════════════════
# 2. OpenBB AGPL-3.0 Isolation & Two-Plane MCP Tool Catalog
# ══════════════════════════════════════════════════════════════════════


def test_backend_never_imports_openbb_directly():
    """License invariant: AGPL-3.0 OpenBB must remain strictly process-isolated over HTTP."""
    import ast

    app_root = Path(__file__).resolve().parents[1] / "app"
    for py_file in app_root.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] != "openbb", f"Direct AGPL openbb import in {py_file}"
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "openbb", f"Direct AGPL openbb import in {py_file}"


def test_openbb_http_client_parses_options_iv_and_fails_honestly_when_unconfigured(monkeypatch):
    monkeypatch.delenv("OPENBB_API_URL", raising=False)
    unconfigured = OpenBBClient()
    res_off = asyncio.run(unconfigured.get_fundamentals("NVDA"))
    assert res_off["available"] is False
    assert res_off["results"] == []

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "results": [
            {"contract_symbol": "NVDA_C", "implied_volatility": 0.42},
            {"contract_symbol": "NVDA_P", "implied_volatility": 0.48},
        ]
    }
    with patch("app.services.openbb_client.httpx.AsyncClient.get", new=AsyncMock(return_value=mock_resp)):
        obb = OpenBBClient(base_url="http://openbb:6900")
        res_iv = asyncio.run(obb.get_options_iv("NVDA"))
    assert res_iv["available"] is True
    assert res_iv["iv_summary"]["contracts"] == 2
    assert res_iv["iv_summary"]["mean_iv"] == pytest.approx(0.45)


def test_two_plane_mcp_catalog_keeps_control_plane_strictly_alphaloop_native(client):
    r = client.get("/api/mcp/tool-catalog")
    assert r.status_code == 200
    body = r.json()
    assert body["architecture"] == "two_plane_mcp"
    assert body["openbb"]["license_isolation"] == "process_isolated_http_agpl3"

    # Every control-plane tool MUST remain AlphaLoop-native and forbid external delegation
    assert len(body["control_plane"]) >= 3
    for tool in body["control_plane"]:
        assert tool["plane"] == "control_plane"
        assert tool["active_backend"] == "alphaloop_native"
        assert tool["external_delegation_allowed"] is False

    # Data-plane includes standardized OpenBB tools
    data_names = {t["name"] for t in body["data_plane"]}
    assert {"openbb_equity_fundamentals", "openbb_macro_calendar", "openbb_options_iv", "openbb_financial_news"}.issubset(data_names)

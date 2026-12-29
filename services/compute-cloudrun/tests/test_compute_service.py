"""Unit tests for the stateless Cloud Run compute service."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app


def _make_bars(n: int = 120, base: float = 100.0, drift: float = 0.002, phase: float = 0.0) -> list[dict]:
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    bars: list[dict] = []
    price = base
    for i in range(n):
        ret = drift + 0.015 * math.sin(i / 5.0 + phase)
        close = max(1.0, price * (1.0 + ret))
        open_p = price
        high = max(open_p, close) * 1.01
        low = min(open_p, close) * 0.99
        bars.append(
            {
                "timestamp": (t0 + timedelta(days=i)).isoformat(),
                "open": round(open_p, 4),
                "high": round(high, 4),
                "low": round(low, 4),
                "close": round(close, 4),
                "volume": round(1000.0 + 250.0 * abs(math.cos(i / 4.0 + phase)), 2),
            }
        )
        price = close
    return bars


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("COMPUTE_CLOUDRUN_SECRET", "test-compute-secret")
    return TestClient(app)


def test_health_probe_unauthenticated(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["engines"]["qlib_alpha158"] is True
    assert body["engines"]["robustness_monte_carlo"] is True


def test_auth_fails_closed_when_secret_unset(monkeypatch):
    monkeypatch.delenv("COMPUTE_CLOUDRUN_SECRET", raising=False)
    c = TestClient(app)
    r = c.post("/v1/robustness", json={"dsl": {}, "candles_by_symbol": {}})
    assert r.status_code == 503


def test_auth_rejects_missing_or_wrong_token(client):
    assert client.post("/v1/robustness", json={"dsl": {}, "candles_by_symbol": {}}).status_code == 401
    r = client.post(
        "/v1/robustness",
        headers={"Authorization": "Bearer wrong-token"},
        json={"dsl": {}, "candles_by_symbol": {}},
    )
    assert r.status_code == 401


def test_qlib_rank_endpoint(client):
    candles = {
        "BTC/USDT": _make_bars(120, 50000, 0.003, 0.1),
        "ETH/USDT": _make_bars(120, 3000, 0.002, 0.6),
        "SOL/USDT": _make_bars(120, 150, 0.004, 1.2),
        "BNB/USDT": _make_bars(120, 600, 0.001, 2.0),
        "AVAX/USDT": _make_bars(120, 35, -0.001, 2.7),
    }
    r = client.post(
        "/v1/factors/qlib-rank",
        headers={"Authorization": "Bearer test-compute-secret"},
        json={"candles_by_symbol": candles, "market": "crypto", "period": "6M", "forward_days": 5},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok"
    assert data["compute_backend"] == "cloud_run"
    assert data["universe_size"] == 5
    assert len(data["rankings"]) == 5
    assert len(data["feature_importances"]) > 0
    assert "ic_mean" in data["metrics"]


def test_robustness_endpoint_with_monte_carlo(client):
    dsl = {
        "timeframe": "1d",
        "indicators": [
            {"name": "ema_fast", "type": "ema", "params": {"period": 5}},
            {"name": "ema_slow", "type": "ema", "params": {"period": 15}},
        ],
        "entry": {"logic": "AND", "conditions": [{"left": "ema_fast", "op": "crosses_above", "right": "ema_slow"}]},
        "exit": {"logic": "AND", "conditions": [{"left": "ema_fast", "op": "crosses_below", "right": "ema_slow"}]},
        "risk": {"stoploss": -0.05},
        "minimal_roi": {"0": 0.08},
    }
    r = client.post(
        "/v1/robustness",
        headers={"Authorization": "Bearer test-compute-secret"},
        json={
            "dsl": dsl,
            "candles_by_symbol": {"BTC/USDT": _make_bars(160, 50000, 0.0015, 0.0)},
            "stoploss_grid": [3.0, 6.0],
            "take_profit_grid": [6.0, 12.0],
            "monte_carlo_runs": 100,
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["compute_backend"] == "cloud_run"
    assert len(data["param_grid"]["cells"]) == 4
    assert data["verdict"] in {"ROBUST", "CAUTION", "OVERFIT_RISK", "INSUFFICIENT_OOS_TRADES"}
    if data["monte_carlo"] is not None:
        assert data["monte_carlo"]["runs"] == 100


def test_forecast_endpoint(client):
    history = [100.0 + i * 0.8 + 1.5 * math.sin(i / 3.0) for i in range(40)]
    r = client.post(
        "/v1/forecast",
        headers={"Authorization": "Bearer test-compute-secret"},
        json={"history": history, "horizon": 7, "model": "auto"},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok"
    assert data["compute_backend"] == "cloud_run"
    assert len(data["points"]) == 7
    assert 0.0 < data["confidence"] <= 0.99
    first_pt = data["points"][0]
    assert first_pt["p10"] <= first_pt["value"] <= first_pt["p90"]

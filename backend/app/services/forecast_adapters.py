from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import numpy as np

from app.services.compute_client import compute_client


class TimesFMAdapter:
    """Google TimesFM time-series forecasting.

    Lazy-loads a `timesfm.TimesFm` model on first forecast call (CPU backend).
    """

    def __init__(self) -> None:
        self._model = None
        self._horizon: int | None = None

    @property
    def available(self) -> bool:
        try:
            import timesfm  # type: ignore  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_model(self, history_len: int = 128, horizon: int = 7):
        if self._model is None or self._horizon != horizon:
            import timesfm
            self._model = timesfm.TimesFm(
                context_len=min(history_len * 2, 512),
                horizon_len=horizon,
                backend="cpu",
            )
            self._horizon = horizon
        return self._model

    async def forecast(self, history: list[float], horizon: int = 7) -> dict[str, Any]:
        if len(history) < 4:
            return {"status": "error", "detail": "Need at least 4 history points", "points": [], "confidence": 0.0}
        if not self.available:
            if compute_client.is_enabled:
                remote = await compute_client.run_forecast(
                    history=history, horizon=horizon, model="timesfm"
                )
                if remote is not None:
                    return remote
            return {
                "status": "unavailable",
                "detail": "TimesFM is not installed.",
                "points": [],
                "confidence": 0.0,
            }
        model = self._get_model(len(history), horizon)
        arr = np.array(history, dtype=np.float64)
        forecast = model.forecast(inputs=[arr], freq=[0])
        means = forecast.mean[0].tolist() if hasattr(forecast, "mean") else forecast[0].tolist()
        stds = forecast.std[0].tolist() if hasattr(forecast, "std") else [0.02] * horizon
        now = datetime.now(timezone.utc)
        points: list[dict[str, Any]] = []
        for i in range(min(horizon, len(means))):
            points.append({
                "date": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
                "value": round(float(means[i]), 4),
            })
        avg_std = float(np.mean(stds[:horizon])) if stds else 0.02
        confidence = max(0, min(0.99, 1.0 - avg_std / (abs(np.mean(history)) + 1e-8)))
        return {
            "status": "ok",
            "points": points[:horizon],
            "confidence": round(confidence, 3),
            "model": "timesfm",
        }


class ChronosAdapter:
    """Amazon Chronos zero-shot time-series forecasting.

    Lazy-loads `amazon/chronos-t5-tiny` on first forecast call.
    Tiny variant runs on CPU with ~8M parameters.
    """

    def __init__(self) -> None:
        self._model = None

    @property
    def available(self) -> bool:
        try:
            import chronos  # type: ignore  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_model(self):
        if self._model is None:
            from chronos import ChronosPipeline
            import torch
            self._model = ChronosPipeline.from_pretrained(
                "amazon/chronos-t5-tiny",
                device_map="cpu",
                torch_dtype=torch.float32,
            )
        return self._model

    async def forecast(self, history: list[float], horizon: int = 7) -> dict[str, Any]:
        if len(history) < 4:
            return {"status": "error", "detail": "Need at least 4 history points", "points": [], "confidence": 0.0}
        if not self.available:
            if compute_client.is_enabled:
                remote = await compute_client.run_forecast(
                    history=history, horizon=horizon, model="chronos"
                )
                if remote is not None:
                    return remote
            return {
                "status": "unavailable",
                "detail": "Chronos is not installed.",
                "points": [],
                "confidence": 0.0,
            }
        import torch
        model = self._get_model()
        context = torch.tensor(history, dtype=torch.float32)
        with torch.no_grad():
            forecast_samples = model.predict(
                context=context,
                prediction_length=horizon,
                num_samples=5,
            )
        samples = forecast_samples.numpy() if hasattr(forecast_samples, "numpy") else forecast_samples
        mean_forecast = np.mean(samples, axis=0) if samples.ndim > 1 else samples
        std_forecast = np.std(samples, axis=0) if samples.ndim > 1 else np.full_like(mean_forecast, 0.02)
        now = datetime.now(timezone.utc)
        points: list[dict[str, Any]] = []
        for i in range(min(horizon, len(mean_forecast))):
            points.append({
                "date": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
                "value": round(float(mean_forecast[i]), 4),
            })
        avg_std = float(np.mean(std_forecast[:horizon]))
        confidence = max(0, min(0.99, 1.0 - avg_std / (abs(np.mean(history)) + 1e-8)))
        return {
            "status": "ok",
            "points": points[:horizon],
            "confidence": round(confidence, 3),
            "model": "chronos-t5-tiny",
        }


def _classify_vol_regime(predicted_horizon_vol_pct: float, realized_vol_pct: float) -> tuple[str, float]:
    """Classify predicted volatility regime and derive a bounded risk-sizing scalar [0.25, 1.25].

    Strictly for volatility-targeted position scaling & risk alerts — never a direct entry signal.
    """
    base = max(realized_vol_pct, 0.5)
    ratio = predicted_horizon_vol_pct / base
    if ratio >= 2.0 or predicted_horizon_vol_pct >= 12.0:
        return "EXTREME", 0.25
    if ratio >= 1.35 or predicted_horizon_vol_pct >= 7.0:
        return "ELEVATED", 0.60
    if ratio <= 0.75 and predicted_horizon_vol_pct <= 2.5:
        return "LOW", 1.15
    return "NORMAL", 1.0


class KronosAdapter:
    """Kronos financial K-line foundation model adapter (MIT license).

    Produces probabilistic price path bands (p10 / p50 / p90) and predicted volatility
    regime for risk scaling and Web/iOS forecast cards. Connects to an isolated HTTP
    Kronos inference service (``KRONOS_SERVICE_URL``) or local ``kronos`` package;
    fails honestly with ``status="unavailable"`` when neither is present.
    """

    def __init__(
        self,
        *,
        service_url: str | None = None,
        service_token: str | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self._service_url_override = service_url
        self._service_token_override = service_token
        self._timeout_s = timeout_s
        self._model = None

    @property
    def service_url(self) -> str:
        raw = self._service_url_override if self._service_url_override is not None else os.getenv("KRONOS_SERVICE_URL", "")
        return (raw or "").strip().rstrip("/")

    @property
    def service_token(self) -> str:
        raw = self._service_token_override if self._service_token_override is not None else os.getenv("KRONOS_SERVICE_TOKEN", "")
        return (raw or "").strip()

    @property
    def local_available(self) -> bool:
        try:
            import kronos  # type: ignore  # noqa: F401
            return True
        except ImportError:
            return False

    @property
    def available(self) -> bool:
        return bool(self.service_url) or self.local_available

    @staticmethod
    def _normalize_band_response(
        raw: dict[str, Any],
        *,
        last_close: float,
        realized_vol_pct: float,
        horizon: int,
    ) -> dict[str, Any]:
        raw_pts = raw.get("points") if isinstance(raw.get("points"), list) else []
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        points: list[dict[str, Any]] = []
        spreads_pct: list[float] = []

        for idx, pt in enumerate(raw_pts[:horizon]):
            if not isinstance(pt, dict):
                continue
            p50 = float(pt.get("p50", pt.get("value", last_close)))
            p10 = float(pt.get("p10", p50))
            p90 = float(pt.get("p90", p50))
            if not (math.isfinite(p10) and math.isfinite(p50) and math.isfinite(p90)):
                continue
            lo, mid, hi = sorted((p10, p50, p90))
            dt_str = str(pt.get("date") or (now + timedelta(days=idx + 1)).isoformat())
            points.append({
                "step": idx + 1,
                "date": dt_str,
                "value": round(mid, 4),
                "p10": round(lo, 4),
                "p50": round(mid, 4),
                "p90": round(hi, 4),
            })
            if last_close > 0:
                # 80% interval width (~2.56 sigma) -> implied 1-sigma move %
                spreads_pct.append(((hi - lo) / max(last_close, 1e-8)) / 2.563 * 100.0)

        pred_vol_pct = (
            round(float(raw["predicted_volatility_pct"]), 2)
            if isinstance(raw.get("predicted_volatility_pct"), (int, float))
            and math.isfinite(float(raw["predicted_volatility_pct"]))
            else (round(float(np.mean(spreads_pct)), 2) if spreads_pct else round(realized_vol_pct, 2))
        )
        vol_regime, risk_scalar = _classify_vol_regime(pred_vol_pct, realized_vol_pct)
        confidence = float(raw.get("confidence", max(0.1, min(0.95, 1.0 - pred_vol_pct / 50.0))))
        confidence = max(0.0, min(0.99, confidence))

        return {
            "status": "ok",
            "model": str(raw.get("model") or "kronos"),
            "signal_policy": "risk_scaling_and_visual_band_only",
            "points": points,
            "confidence": round(confidence, 3),
            "predicted_volatility_pct": pred_vol_pct,
            "realized_volatility_pct": round(realized_vol_pct, 2),
            "volatility_regime": vol_regime,
            "suggested_vol_risk_scalar": risk_scalar,
            "volatility_alert": vol_regime in ("ELEVATED", "EXTREME"),
        }

    async def forecast_ohlcv(
        self,
        candles: list[dict[str, Any]],
        *,
        symbol: str = "BTC/USDT",
        timeframe: str = "1h",
        horizon: int = 12,
        num_samples: int = 32,
    ) -> dict[str, Any]:
        closes = [
            float(c["close"])
            for c in candles
            if isinstance(c, dict)
            and isinstance(c.get("close"), (int, float))
            and math.isfinite(float(c["close"]))
            and float(c["close"]) > 0
        ]
        if len(closes) < 8:
            return {
                "status": "error",
                "detail": "Need at least 8 valid OHLCV candles for Kronos forecast",
                "points": [],
                "confidence": 0.0,
            }

        arr = np.asarray(closes, dtype=float)
        rets = np.diff(arr) / np.maximum(arr[:-1], 1e-9)
        realized_vol_pct = float(np.std(rets, ddof=1) * math.sqrt(max(1, horizon)) * 100.0) if len(rets) > 1 else 1.0
        last_close = float(arr[-1])

        if self.service_url:
            headers = {"Content-Type": "application/json"}
            if self.service_token:
                headers["Authorization"] = f"Bearer {self.service_token}"
            payload = {
                "symbol": symbol,
                "timeframe": timeframe,
                "horizon": int(horizon),
                "num_samples": int(num_samples),
                "candles": candles[-512:],
            }
            try:
                async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                    resp = await client.post(f"{self.service_url}/v1/forecast", json=payload, headers=headers)
                    resp.raise_for_status()
                    raw = resp.json()
                return self._normalize_band_response(
                    raw,
                    last_close=last_close,
                    realized_vol_pct=realized_vol_pct,
                    horizon=horizon,
                )
            except Exception as exc:
                return {
                    "status": "unavailable",
                    "detail": f"Kronos inference service error: {str(exc)[:180]}",
                    "points": [],
                    "confidence": 0.0,
                    "model": "kronos",
                }

        if compute_client.is_enabled:
            remote = await compute_client.run_forecast(history=closes, horizon=horizon, model="kronos")
            if remote is not None:
                return self._normalize_band_response(
                    remote,
                    last_close=last_close,
                    realized_vol_pct=realized_vol_pct,
                    horizon=horizon,
                )

        return {
            "status": "unavailable",
            "detail": "Kronos service is not configured (set KRONOS_SERVICE_URL or install local kronos runtime).",
            "points": [],
            "confidence": 0.0,
            "model": "kronos",
        }

    async def forecast(self, history: list[float], horizon: int = 7) -> dict[str, Any]:
        """Unified close-series interface aligned with TimesFMAdapter & ChronosAdapter."""
        candles = [{"open": x, "high": x, "low": x, "close": x, "volume": 0.0} for x in history]
        return await self.forecast_ohlcv(candles, horizon=horizon)


async def forecast_ensemble_compare(history: list[float], *, horizon: int = 7) -> dict[str, Any]:
    """Query Kronos, TimesFM, and Chronos side-by-side under one unified schema."""
    kronos = await KronosAdapter().forecast(history, horizon=horizon)
    timesfm = await TimesFMAdapter().forecast(history, horizon=horizon)
    chronos = await ChronosAdapter().forecast(history, horizon=horizon)
    return {
        "horizon": horizon,
        "models": {
            "kronos": kronos,
            "timesfm": timesfm,
            "chronos": chronos,
        },
        "available_models": [
            name for name, res in (("kronos", kronos), ("timesfm", timesfm), ("chronos", chronos))
            if res.get("status") == "ok"
        ],
    }

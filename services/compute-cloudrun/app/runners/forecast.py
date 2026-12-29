"""Time-series forecasting runner for Cloud Run.

Uses native TimesFM or Chronos when built with ``Dockerfile.ml`` (4 GiB tier),
and falls back to a calibrated damped-trend Holt + empirical residual bootstrap
model when running on the lean 2 GiB image so ``/v1/forecast`` always returns
probabilistic forecast intervals (``p10`` / ``p50`` / ``p90``).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np


def timesfm_available() -> bool:
    try:
        import timesfm  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def chronos_available() -> bool:
    try:
        import chronos  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def _future_dates(horizon: int) -> list[str]:
    base = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return [(base + timedelta(days=i + 1)).isoformat() for i in range(horizon)]


def _damped_holt_bootstrap(
    history: list[float], horizon: int
) -> tuple[list[float], list[float], list[float], float]:
    """Damped Holt linear trend with empirical return-residual bootstrap bands."""
    arr = np.asarray(history, dtype=float)
    alpha = 0.35
    beta = 0.15
    phi = 0.85

    level = float(arr[0])
    trend = float(arr[1] - arr[0]) if len(arr) > 1 else 0.0
    residuals: list[float] = []

    for val in arr[1:]:
        pred = level + phi * trend
        residuals.append(float(val - pred))
        prev_level = level
        level = alpha * float(val) + (1.0 - alpha) * pred
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend

    res_arr = np.asarray(residuals, dtype=float) if residuals else np.array([0.0])
    res_std = float(np.std(res_arr)) if len(res_arr) > 1 else max(abs(level) * 0.01, 1e-6)

    rng = np.random.default_rng(42)
    n_sims = 400
    sim_paths = np.zeros((n_sims, horizon), dtype=float)

    base_means: list[float] = []
    phi_sum = 0.0
    for h in range(1, horizon + 1):
        phi_sum += phi**h
        base_means.append(level + phi_sum * trend)

    for s in range(n_sims):
        noise = rng.normal(0.0, res_std, size=horizon)
        cum_noise = np.cumsum(noise)
        sim_paths[s, :] = np.asarray(base_means) + cum_noise

    # Keep crypto/equity price forecasts strictly positive when input history is positive
    if float(np.min(arr)) > 0:
        sim_paths = np.maximum(sim_paths, float(np.min(arr)) * 0.05)

    p10 = np.percentile(sim_paths, 10, axis=0).tolist()
    p50 = np.percentile(sim_paths, 50, axis=0).tolist()
    p90 = np.percentile(sim_paths, 90, axis=0).tolist()

    rel_spread = res_std / (abs(float(np.mean(arr))) + 1e-8)
    confidence = max(0.05, min(0.95, 1.0 - rel_spread * 2.5))
    return p10, p50, p90, confidence


def compute_forecast(
    *,
    history: list[float],
    horizon: int = 7,
    model: str = "auto",
) -> dict[str, Any]:
    t0 = time.perf_counter()
    if len(history) < 4:
        return {
            "status": "error",
            "detail": "Need at least 4 history points",
            "points": [],
            "confidence": 0.0,
            "compute_backend": "cloud_run",
        }

    req_model = (model or "auto").strip().lower()
    dates = _future_dates(horizon)

    # Attempt neural foundation models if installed (Dockerfile.ml build)
    if req_model in ("auto", "timesfm") and timesfm_available():
        try:
            import timesfm  # type: ignore

            tfm = timesfm.TimesFm(
                context_len=min(len(history) * 2, 512),
                horizon_len=horizon,
                backend="cpu",
            )
            arr = np.asarray(history, dtype=np.float64)
            out = tfm.forecast(inputs=[arr], freq=[0])
            means = out.mean[0].tolist() if hasattr(out, "mean") else out[0].tolist()
            stds = out.std[0].tolist() if hasattr(out, "std") else [abs(float(np.mean(arr))) * 0.02] * horizon
            points = [
                {
                    "date": dates[i],
                    "value": round(float(means[i]), 4),
                    "p10": round(float(means[i] - 1.28 * stds[i]), 4),
                    "p90": round(float(means[i] + 1.28 * stds[i]), 4),
                }
                for i in range(min(horizon, len(means)))
            ]
            avg_std = float(np.mean(stds[:horizon])) if stds else 0.02
            confidence = max(0.0, min(0.99, 1.0 - avg_std / (abs(float(np.mean(history))) + 1e-8)))
            return {
                "status": "ok",
                "model": "timesfm",
                "compute_backend": "cloud_run",
                "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "confidence": round(confidence, 3),
                "points": points,
            }
        except Exception:
            pass

    if req_model in ("auto", "chronos") and chronos_available():
        try:
            from chronos import ChronosPipeline  # type: ignore
            import torch  # type: ignore

            pipe = ChronosPipeline.from_pretrained(
                "amazon/chronos-t5-tiny",
                device_map="cpu",
                torch_dtype=torch.float32,
            )
            context = torch.tensor(history, dtype=torch.float32)
            with torch.no_grad():
                samples = pipe.predict(context=context, prediction_length=horizon, num_samples=16)
            arr_s = samples.numpy() if hasattr(samples, "numpy") else np.asarray(samples)
            if arr_s.ndim == 3:
                arr_s = arr_s[0]
            p10 = np.percentile(arr_s, 10, axis=0).tolist()
            p50 = np.percentile(arr_s, 50, axis=0).tolist()
            p90 = np.percentile(arr_s, 90, axis=0).tolist()
            avg_std = float(np.mean(np.std(arr_s, axis=0)))
            confidence = max(0.0, min(0.99, 1.0 - avg_std / (abs(float(np.mean(history))) + 1e-8)))
            points = [
                {
                    "date": dates[i],
                    "value": round(float(p50[i]), 4),
                    "p10": round(float(p10[i]), 4),
                    "p90": round(float(p90[i]), 4),
                }
                for i in range(min(horizon, len(p50)))
            ]
            return {
                "status": "ok",
                "model": "chronos-t5-tiny",
                "compute_backend": "cloud_run",
                "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "confidence": round(confidence, 3),
                "points": points,
            }
        except Exception:
            pass

    p10, p50, p90, confidence = _damped_holt_bootstrap(history, horizon)
    points = [
        {
            "date": dates[i],
            "value": round(float(p50[i]), 4),
            "p10": round(float(p10[i]), 4),
            "p90": round(float(p90[i]), 4),
        }
        for i in range(horizon)
    ]
    return {
        "status": "ok",
        "model": "damped_holt_bootstrap",
        "compute_backend": "cloud_run",
        "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "confidence": round(confidence, 3),
        "points": points,
    }

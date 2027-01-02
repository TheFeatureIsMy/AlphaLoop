"""Isolated Kronos Financial Time-Series Inference Sidecar (MIT License).

Exposes ``GET /health`` and ``POST /v1/forecast`` matching ``KronosAdapter`` in AlphaLoop.
Strictly fail-honest: returns HTTP 503 when Kronos model weights are not loaded.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

KRONOS_TOKEN = os.getenv("KRONOS_SERVICE_TOKEN", "").strip()
KRONOS_MODEL_ID = os.getenv("KRONOS_MODEL_ID", "NeoQuasar/Kronos-small").strip()
KRONOS_TOKENIZER_ID = os.getenv("KRONOS_TOKENIZER_ID", "NeoQuasar/Kronos-Tokenizer-base").strip()

_predictor = None
_load_error: str | None = None

try:
    from model import Kronos, KronosPredictor, KronosTokenizer  # type: ignore[import-not-found]

    _tok = KronosTokenizer.from_pretrained(KRONOS_TOKENIZER_ID)
    _mdl = Kronos.from_pretrained(KRONOS_MODEL_ID)
    _predictor = KronosPredictor(_mdl, _tok, device=os.getenv("KRONOS_DEVICE", "cpu"))
except Exception as exc:
    _load_error = str(exc)

app = FastAPI(title="AlphaLoop Kronos Inference Sidecar", version="1.0.0")


class ForecastRequest(BaseModel):
    symbol: str = "BTC/USDT"
    timeframe: str = "1h"
    horizon: int = Field(default=12, ge=1, le=96)
    num_samples: int = Field(default=32, ge=5, le=200)
    candles: list[dict[str, Any]] = Field(default_factory=list)


def _check_auth(authorization: str | None) -> None:
    if not KRONOS_TOKEN:
        return
    if authorization != f"Bearer {KRONOS_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid bearer token")


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": _predictor is not None,
        "model_id": KRONOS_MODEL_ID,
        "loaded": _predictor is not None,
        "error": _load_error,
    }


@app.post("/v1/forecast")
def forecast(body: ForecastRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    if _predictor is None:
        raise HTTPException(
            status_code=503,
            detail=f"Kronos model weights not loaded ({_load_error or 'install Kronos model package'})",
        )
    import numpy as np
    import pandas as pd

    df = pd.DataFrame(body.candles)
    for col in ("open", "high", "low", "close"):
        if col not in df.columns:
            raise HTTPException(status_code=422, detail=f"Missing candle column: {col}")
    if "volume" not in df.columns:
        df["volume"] = 0.0

    ts = pd.to_datetime(df.get("timestamp", pd.date_range("2026-01-01", periods=len(df), freq="1h")), utc=True)
    future_ts = pd.date_range(start=ts.iloc[-1], periods=body.horizon + 1, freq="1h")[1:]
    sample_closes: list[np.ndarray] = []
    for _ in range(min(body.num_samples, 32)):
        pred_df = _predictor.predict(df=df[["open", "high", "low", "close", "volume"]], x_timestamp=ts, y_timestamp=future_ts, pred_len=body.horizon, T=1.0, top_p=0.9)
        sample_closes.append(pred_df["close"].to_numpy(dtype=float))

    mat = np.vstack(sample_closes)
    points = []
    for i in range(body.horizon):
        col = mat[:, i]
        points.append({
            "date": future_ts[i].isoformat(),
            "p10": round(float(np.percentile(col, 10)), 4),
            "p50": round(float(np.percentile(col, 50)), 4),
            "p90": round(float(np.percentile(col, 90)), 4),
        })
    return {"model": KRONOS_MODEL_ID, "points": points}

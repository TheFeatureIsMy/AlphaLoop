"""Stateless Google Cloud Run burst-compute offload client.

Mirrors the Nautilus sidecar pattern: when ``COMPUTE_CLOUDRUN_URL`` is unset or
the remote service is unreachable/times out, every method returns ``None`` so
callers transparently fall back to lightweight local execution on ECS.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import httpx
import pandas as pd

from app.config import settings

logger = logging.getLogger(__name__)

_TRANSIENT_STATUSES = {502, 503, 504}


def serialize_candles_map(
    candles_map: dict[str, pd.DataFrame],
    *,
    max_bars_per_symbol: int = 1500,
) -> dict[str, list[dict[str, Any]]]:
    """Convert OHLCV DataFrames into compact JSON-serializable bar lists."""
    serialized: dict[str, list[dict[str, Any]]] = {}
    for sym, df in candles_map.items():
        if df is None or df.empty:
            continue
        sub = df.tail(max_bars_per_symbol)
        bars: list[dict[str, Any]] = []
        for idx, row in sub.iterrows():
            ts = idx.isoformat() if hasattr(idx, "isoformat") else str(idx)
            close_val = float(row["close"])
            bars.append(
                {
                    "timestamp": ts,
                    "open": float(row["open"]) if "open" in row and pd.notna(row["open"]) else close_val,
                    "high": float(row["high"]) if "high" in row and pd.notna(row["high"]) else close_val,
                    "low": float(row["low"]) if "low" in row and pd.notna(row["low"]) else close_val,
                    "close": close_val,
                    "volume": float(row["volume"]) if "volume" in row and pd.notna(row["volume"]) else 0.0,
                }
            )
        if bars:
            serialized[sym] = bars
    return serialized


class ComputeCloudRunClient:
    """HTTP client for ``services/compute-cloudrun`` with cold-start retry and fallback."""

    def __init__(
        self,
        base_url: str | None = None,
        secret: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self._base_url_override = base_url
        self._secret_override = secret
        self._timeout_override = timeout_s

    @property
    def base_url(self) -> str:
        raw = self._base_url_override if self._base_url_override is not None else settings.compute_cloudrun_url
        return (raw or "").strip().rstrip("/")

    @property
    def secret(self) -> str:
        raw = self._secret_override if self._secret_override is not None else settings.compute_cloudrun_secret
        return (raw or "").strip()

    @property
    def timeout_s(self) -> float:
        if self._timeout_override is not None:
            return float(self._timeout_override)
        return float(settings.compute_cloudrun_timeout_s or 120.0)

    @property
    def is_enabled(self) -> bool:
        return bool(self.base_url and self.secret)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.secret}",
            "X-Request-Id": uuid.uuid4().hex,
            "Content-Type": "application/json",
        }

    def run_robustness(
        self,
        *,
        dsl: dict[str, Any],
        candles_map: dict[str, pd.DataFrame],
        timeframe: str,
        data_source_mode: str,
        initial_capital: float,
        max_open_trades: int,
        fee: float,
        slippage_bps: float,
        is_ratio: float,
        stoploss_grid: list[float] | None,
        take_profit_grid: list[float] | None,
        monte_carlo_runs: int = 200,
    ) -> dict[str, Any] | None:
        if not self.is_enabled:
            return None
        payload: dict[str, Any] = {
            "dsl": dsl,
            "candles_by_symbol": serialize_candles_map(candles_map, max_bars_per_symbol=2000),
            "timeframe": timeframe,
            "data_source_mode": data_source_mode,
            "initial_capital": initial_capital,
            "max_open_trades": max_open_trades,
            "fee": fee,
            "slippage_bps": slippage_bps,
            "is_ratio": is_ratio,
            "monte_carlo_runs": monte_carlo_runs,
        }
        if stoploss_grid is not None:
            payload["stoploss_grid"] = stoploss_grid
        if take_profit_grid is not None:
            payload["take_profit_grid"] = take_profit_grid

        url = f"{self.base_url}/v1/robustness"
        for attempt in range(2):
            try:
                with httpx.Client(timeout=self.timeout_s) as client:
                    resp = client.post(url, json=payload, headers=self._headers())
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("ok"):
                        return data
                    return None
                if resp.status_code in _TRANSIENT_STATUSES and attempt == 0:
                    logger.warning("Cloud Run robustness got HTTP %s; retrying once", resp.status_code)
                    continue
                logger.warning("Cloud Run robustness failed (HTTP %s); falling back locally", resp.status_code)
                return None
            except Exception as exc:
                if attempt == 0:
                    logger.warning("Cloud Run robustness error (%s); retrying once", exc)
                    continue
                logger.warning("Cloud Run robustness unreachable (%s); falling back locally", exc)
                return None
        return None

    async def run_qlib_rank(
        self,
        *,
        ohlcv_map: dict[str, pd.DataFrame],
        market: str,
        period: str,
        forward_days: int,
        train_ratio: float,
    ) -> dict[str, Any] | None:
        if not self.is_enabled:
            return None
        payload = {
            "candles_by_symbol": serialize_candles_map(ohlcv_map, max_bars_per_symbol=1000),
            "market": market,
            "period": period,
            "forward_days": forward_days,
            "train_ratio": train_ratio,
        }
        url = f"{self.base_url}/v1/factors/qlib-rank"
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                    resp = await client.post(url, json=payload, headers=self._headers())
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("status") == "ok":
                        return data
                    return None
                if resp.status_code in _TRANSIENT_STATUSES and attempt == 0:
                    logger.warning("Cloud Run Qlib rank got HTTP %s; retrying once", resp.status_code)
                    continue
                logger.warning("Cloud Run Qlib rank failed (HTTP %s); falling back locally", resp.status_code)
                return None
            except Exception as exc:
                if attempt == 0:
                    logger.warning("Cloud Run Qlib rank error (%s); retrying once", exc)
                    continue
                logger.warning("Cloud Run Qlib rank unreachable (%s); falling back locally", exc)
                return None
        return None

    async def run_forecast(
        self,
        *,
        history: list[float],
        horizon: int = 7,
        model: str = "auto",
    ) -> dict[str, Any] | None:
        if not self.is_enabled:
            return None
        payload = {
            "history": [float(x) for x in history[-2000:]],
            "horizon": int(horizon),
            "model": model,
        }
        url = f"{self.base_url}/v1/forecast"
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                    resp = await client.post(url, json=payload, headers=self._headers())
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("status") == "ok":
                        return data
                    return None
                if resp.status_code in _TRANSIENT_STATUSES and attempt == 0:
                    logger.warning("Cloud Run forecast got HTTP %s; retrying once", resp.status_code)
                    continue
                logger.warning("Cloud Run forecast failed (HTTP %s)", resp.status_code)
                return None
            except Exception as exc:
                if attempt == 0:
                    logger.warning("Cloud Run forecast error (%s); retrying once", exc)
                    continue
                logger.warning("Cloud Run forecast unreachable (%s)", exc)
                return None
        return None


compute_client = ComputeCloudRunClient()

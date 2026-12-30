"""Unified Point-in-Time Strategy Context Service.

Wires real Derivatives telemetry (Binance Futures Funding Rate & Open Interest)
and persisted Manipulation Radar scores into both historical backtests and
LiveDSLStrategyRunner without lookahead bias or silent pass-through gaps.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.manipulation import ManipulationCaseRecord
from app.services.equity_market_data import is_equity_symbol
from app.services.market_data_bus import market_data_bus
from app.services.providers.http_client import binance_pair, fetch_json

logger = logging.getLogger(__name__)

_FAPI_BASE = "https://fapi.binance.com"
_OI_PERIOD_MAP = {
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "6h": "6h",
    "12h": "12h",
    "1d": "1d",
}
_DERIVATIVE_INDICATORS = {"funding_rate", "open_interest", "oi_change_pct"}
_DERIVATIVE_RULE_TYPES = {"funding_filter"}


def _iter_dsl_rules(dsl: dict[str, Any]) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    for key in ("entry", "entry_logic", "exit", "exit_logic", "short_entry", "short_entry_logic", "short_exit", "short_exit_logic"):
        grp = dsl.get(key)
        if isinstance(grp, dict) and isinstance(grp.get("rules"), list):
            rules.extend(r for r in grp["rules"] if isinstance(r, dict))
    if isinstance(dsl.get("filters"), list):
        rules.extend(r for r in dsl["filters"] if isinstance(r, dict))
    return rules


def dsl_requires_derivatives(dsl: dict[str, Any]) -> bool:
    for r in _iter_dsl_rules(dsl):
        if r.get("type") in _DERIVATIVE_RULE_TYPES:
            return True
        if r.get("indicator") in _DERIVATIVE_INDICATORS or r.get("cross_indicator") in _DERIVATIVE_INDICATORS:
            return True
    return False


def dsl_requires_manipulation(dsl: dict[str, Any]) -> bool:
    return any(r.get("type") == "manipulation_score_filter" for r in _iter_dsl_rules(dsl))


def extract_required_htfs(dsl: dict[str, Any], base_timeframe: str) -> list[str]:
    """Return sorted unique higher timeframes referenced by rule params."""
    base = (base_timeframe or "1h").strip()
    htfs: list[str] = []
    for r in _iter_dsl_rules(dsl):
        for p_key in ("params", "cross_params", "rhs_params"):
            p = r.get(p_key)
            if isinstance(p, dict):
                tf = str(p.get("timeframe") or "").strip()
                if tf and tf != base and tf not in htfs:
                    htfs.append(tf)
    return htfs


def _to_utc_ts_series(raw: pd.Series | pd.Index) -> pd.Series:
    if pd.api.types.is_numeric_dtype(raw):
        vals = pd.to_numeric(raw, errors="coerce")
        unit = "ms" if vals.dropna().abs().median() > 1e11 else "s"
        dt = pd.to_datetime(vals, unit=unit, utc=True, errors="coerce")
    else:
        dt = pd.to_datetime(raw, utc=True, errors="coerce")
    return pd.Series(dt).dt.as_unit("ns")


async def fetch_binance_derivatives_history(
    symbol: str,
    timeframe: str = "1h",
    limit: int = 240,
    *,
    ttl_s: float = 60.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch public Binance Futures historical Funding Rate & Open Interest."""
    clean_sym = symbol.strip().upper()
    if not clean_sym or is_equity_symbol(clean_sym):
        return [], []

    period = _OI_PERIOD_MAP.get((timeframe or "1h").strip(), "1h")
    n = max(10, min(int(limit or 240), 500))
    cache_key = f"alphaloop:deriv:{clean_sym}:{period}:{n}"
    cached = market_data_bus._read_cache(cache_key)
    if isinstance(cached, dict):
        return list(cached.get("funding") or []), list(cached.get("oi") or [])

    pair = binance_pair(clean_sym)
    fr_limit = max(10, min(n, 1000))
    oi_limit = max(10, min(n, 500))
    (_, fr_raw), (_, oi_raw) = await asyncio.gather(
        fetch_json(f"{_FAPI_BASE}/fapi/v1/fundingRate", params={"symbol": pair, "limit": fr_limit}, timeout_s=8.0),
        fetch_json(f"{_FAPI_BASE}/futures/data/openInterestHist", params={"symbol": pair, "period": period, "limit": oi_limit}, timeout_s=8.0),
    )

    funding_rows: list[dict[str, Any]] = []
    if isinstance(fr_raw, list):
        for item in fr_raw:
            try:
                funding_rows.append({
                    "timestamp": int(item["fundingTime"]),
                    "funding_rate": float(item["fundingRate"]),
                })
            except (KeyError, TypeError, ValueError):
                continue

    oi_rows: list[dict[str, Any]] = []
    if isinstance(oi_raw, list):
        for item in oi_raw:
            try:
                oi_val = float(item.get("sumOpenInterestValue") or item.get("sumOpenInterest") or 0.0)
                oi_rows.append({
                    "timestamp": int(item["timestamp"]),
                    "open_interest": oi_val,
                })
            except (KeyError, TypeError, ValueError):
                continue

    if funding_rows or oi_rows:
        market_data_bus._write_cache(cache_key, {"funding": funding_rows, "oi": oi_rows}, ttl_s=ttl_s)
    return funding_rows, oi_rows


def fetch_binance_derivatives_history_sync(
    symbol: str,
    timeframe: str = "1h",
    limit: int = 240,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Synchronous wrapper safe inside sync backtest methods."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(fetch_binance_derivatives_history(symbol, timeframe, limit))
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, fetch_binance_derivatives_history(symbol, timeframe, limit)).result()


def enrich_ohlcv_with_derivatives_df(
    df: pd.DataFrame,
    funding_rows: list[dict[str, Any]] | None = None,
    oi_rows: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Attach point-in-time `funding_rate`, `open_interest`, and `oi_change_pct` to OHLCV DataFrame.

    Uses strict backward `merge_asof` on UTC timestamps so future funding/OI values
    never leak into earlier bars.
    """
    if df is None or df.empty:
        return df

    out = df.copy()
    if isinstance(out.index, pd.DatetimeIndex):
        bar_ts = out.index.tz_convert("UTC") if out.index.tzinfo else out.index.tz_localize("UTC")
    elif "timestamp" in out.columns:
        bar_ts = _to_utc_ts_series(out["timestamp"])
    else:
        return out

    if pd.Series(bar_ts).isna().all():
        return out

    left = pd.DataFrame({"_bar_ts": pd.Series(bar_ts).dt.as_unit("ns"), "_pos": np.arange(len(out))}).sort_values("_bar_ts")

    if funding_rows:
        fr_df = pd.DataFrame(funding_rows)
        if not fr_df.empty and "timestamp" in fr_df.columns and "funding_rate" in fr_df.columns:
            fr_df["_ts"] = _to_utc_ts_series(fr_df["timestamp"])
            fr_df["funding_rate"] = pd.to_numeric(fr_df["funding_rate"], errors="coerce")
            fr_df = fr_df.dropna(subset=["_ts", "funding_rate"]).sort_values("_ts")
            if not fr_df.empty:
                merged_fr = pd.merge_asof(
                    left[["_bar_ts", "_pos"]],
                    fr_df[["_ts", "funding_rate"]],
                    left_on="_bar_ts",
                    right_on="_ts",
                    direction="backward",
                ).sort_values("_pos")
                out["funding_rate"] = merged_fr["funding_rate"].to_numpy()

    if oi_rows:
        oi_df = pd.DataFrame(oi_rows)
        if not oi_df.empty and "timestamp" in oi_df.columns and "open_interest" in oi_df.columns:
            oi_df["_ts"] = _to_utc_ts_series(oi_df["timestamp"])
            oi_df["open_interest"] = pd.to_numeric(oi_df["open_interest"], errors="coerce")
            oi_df = oi_df.dropna(subset=["_ts", "open_interest"]).sort_values("_ts")
            if not oi_df.empty:
                merged_oi = pd.merge_asof(
                    left[["_bar_ts", "_pos"]],
                    oi_df[["_ts", "open_interest"]],
                    left_on="_bar_ts",
                    right_on="_ts",
                    direction="backward",
                ).sort_values("_pos")
                oi_series = pd.Series(merged_oi["open_interest"].to_numpy(), index=out.index, dtype=float)
                out["open_interest"] = oi_series
                out["oi_change_pct"] = (oi_series.pct_change().replace([np.inf, -np.inf], np.nan) * 100.0).fillna(0.0)

    return out


def compute_composite_manipulation_score(scores: dict[str, Any] | None) -> float | None:
    """Normalize persisted 0..100 ManipulationScore dict into a 0..1 composite risk score."""
    if not isinstance(scores, dict) or not scores:
        return None
    vals: list[float] = []
    for k in (
        "stop_hunt_score",
        "pump_dump_score",
        "liquidity_trap_score",
        "funding_squeeze_score",
        "holder_concentration_score",
    ):
        raw = scores.get(k)
        if raw is not None:
            try:
                vals.append(float(raw))
            except (TypeError, ValueError):
                continue
    if not vals:
        return None
    peak = max(vals)
    norm = peak / 100.0 if peak > 1.0 else peak
    return round(max(0.0, min(1.0, norm)), 4)


def inject_manipulation_context(
    db: Session,
    dsl: dict[str, Any],
    symbol: str,
    cache: dict[str, Any],
    *,
    timeframe: str = "1h",
    refresh_if_missing: bool = False,
    max_age_minutes: int = 90,
) -> dict[str, Any]:
    """Inject latest persisted ManipulationScore & lifecycle stage into DSL evaluation cache.

    Always populates ``__manipulation_score__`` (float or None) when the DSL uses
    ``manipulation_score_filter`` so ``missing_data_policy="reject"`` fails closed.
    """
    cache["__runtime_context_injected__"] = True
    if not dsl_requires_manipulation(dsl):
        return {"used": False}

    from app.services.manipulation.radar_service import ManipulationRadarService, build_live_radar_service

    radar = ManipulationRadarService(db)
    record = radar.get_latest_score(symbol)
    now = datetime.now(timezone.utc)
    is_stale = True
    if record is not None and record.created_at is not None:
        created = record.created_at if record.created_at.tzinfo else record.created_at.replace(tzinfo=timezone.utc)
        is_stale = (now - created) > timedelta(minutes=max(1, int(max_age_minutes)))

    if (record is None or is_stale) and refresh_if_missing:
        try:
            live_radar = build_live_radar_service(db)
            live_radar.scan_symbol(symbol, timeframe or "1h")
            record = radar.get_latest_score(symbol)
        except Exception as exc:
            logger.debug("Manipulation refresh skipped for %s: %s", symbol, exc)

    score_norm = compute_composite_manipulation_score(record.scores if record else None)
    case_row = db.scalar(
        select(ManipulationCaseRecord)
        .where(ManipulationCaseRecord.symbol == symbol)
        .order_by(ManipulationCaseRecord.updated_at.desc())
        .limit(1)
    )
    stage = case_row.lifecycle_stage if case_row is not None else None

    cache["__manipulation_score__"] = score_norm
    cache["__manipulation_stage__"] = stage
    return {
        "used": True,
        "score": score_norm,
        "stage": stage,
        "risk_level": record.risk_level if record else None,
        "available": score_norm is not None,
    }

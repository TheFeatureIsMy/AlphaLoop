"""StrategyRuleDSL Interpreter — pure Python, no eval/exec, no Freqtrade dependency.

Evaluates validated RulePackage against pandas DataFrames.
All unknown indicators/operators fail closed (return False/NaN).
"""
from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

SUPPORTED_SCHEMA_VERSIONS = {"2.5", "3.0"}

# ── Indicator computation ───────────────────────────────────────────

def compute_indicator(df: pd.DataFrame, name: str, params: dict[str, Any]) -> pd.Series:
    try:
        return _INDICATOR_MAP[name](df, params)
    except KeyError:
        logger.warning("unknown indicator '%s', returning NaN", name)
        return pd.Series(np.nan, index=df.index)
    except Exception:
        logger.exception("error computing indicator '%s'", name)
        return pd.Series(np.nan, index=df.index)


def _rsi(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 14))
    delta = df["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _ema(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 20))
    return df["close"].ewm(span=period, min_periods=period, adjust=False).mean()


def _sma(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 20))
    return df["close"].rolling(window=period, min_periods=period).mean()


def _macd(df: pd.DataFrame, params: dict) -> pd.Series:
    fast = int(params.get("fast", 12))
    slow = int(params.get("slow", 26))
    ema_fast = df["close"].ewm(span=fast, min_periods=fast, adjust=False).mean()
    ema_slow = df["close"].ewm(span=slow, min_periods=slow, adjust=False).mean()
    return ema_fast - ema_slow


def _macd_signal(df: pd.DataFrame, params: dict) -> pd.Series:
    signal_period = int(params.get("signal", 9))
    macd_line = _macd(df, params)
    return macd_line.ewm(span=signal_period, min_periods=signal_period, adjust=False).mean()


def _bb_upper(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 20))
    std_dev = float(params.get("std", 2.0))
    sma = df["close"].rolling(window=period, min_periods=period).mean()
    std = df["close"].rolling(window=period, min_periods=period).std()
    return sma + std_dev * std


def _bb_lower(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 20))
    std_dev = float(params.get("std", 2.0))
    sma = df["close"].rolling(window=period, min_periods=period).mean()
    std = df["close"].rolling(window=period, min_periods=period).std()
    return sma - std_dev * std


def _atr(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 14))
    high = df["high"]
    low = df["low"]
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(window=period, min_periods=period).mean()


def _volume(df: pd.DataFrame, params: dict) -> pd.Series:
    return df["volume"].astype(float)


def _volume_sma(df: pd.DataFrame, params: dict) -> pd.Series:
    period = int(params.get("period", 20))
    return df["volume"].astype(float).rolling(window=period, min_periods=period).mean()


def _price_col(col: str):
    def _fn(df: pd.DataFrame, params: dict) -> pd.Series:
        return df[col].astype(float)
    return _fn


def _optional_df_col(col: str):
    def _fn(df: pd.DataFrame, params: dict) -> pd.Series:
        if col in df.columns:
            return pd.to_numeric(df[col], errors="coerce").astype(float)
        return pd.Series(np.nan, index=df.index, dtype=float)
    return _fn


_INDICATOR_MAP = {
    "rsi": _rsi,
    "ema": _ema,
    "sma": _sma,
    "macd": _macd,
    "macd_signal": _macd_signal,
    "bb_upper": _bb_upper,
    "bb_lower": _bb_lower,
    "atr": _atr,
    "volume": _volume,
    "volume_sma": _volume_sma,
    "close": _price_col("close"),
    "open": _price_col("open"),
    "high": _price_col("high"),
    "low": _price_col("low"),
    "funding_rate": _optional_df_col("funding_rate"),
    "open_interest": _optional_df_col("open_interest"),
    "oi_change_pct": _optional_df_col("oi_change_pct"),
}


# ── Operator evaluation (vectorized) ───────────────────────────────

def apply_operator(series: pd.Series, operator: str, value: Any = None,
                   min_value: Any = None, max_value: Any = None,
                   other_series: pd.Series | None = None) -> pd.Series:
    try:
        return _OPERATOR_MAP[operator](series, value, min_value, max_value, other_series)
    except KeyError:
        logger.warning("unknown operator '%s', returning False", operator)
        return pd.Series(False, index=series.index)
    except Exception:
        logger.exception("error applying operator '%s'", operator)
        return pd.Series(False, index=series.index)


def _op_gt(s, v, _mn, _mx, other): return s > (other if other is not None else v)
def _op_gte(s, v, _mn, _mx, other): return s >= (other if other is not None else v)
def _op_lt(s, v, _mn, _mx, other): return s < (other if other is not None else v)
def _op_lte(s, v, _mn, _mx, other): return s <= (other if other is not None else v)
def _op_eq(s, v, _mn, _mx, other): return s == (other if other is not None else v)
def _op_neq(s, v, _mn, _mx, other): return s != (other if other is not None else v)

def _op_between(s, _v, mn, mx, *_): return (s >= mn) & (s <= mx)
def _op_not_between(s, _v, mn, mx, *_): return (s < mn) | (s > mx)

def _op_crosses_above(s, _v, _mn, _mx, other):
    prev_s = s.shift(1)
    prev_o = other.shift(1)
    return (prev_s <= prev_o) & (s > other)

def _op_crosses_below(s, _v, _mn, _mx, other):
    prev_s = s.shift(1)
    prev_o = other.shift(1)
    return (prev_s >= prev_o) & (s < other)


_OPERATOR_MAP = {
    ">": _op_gt, ">=": _op_gte, "<": _op_lt, "<=": _op_lte,
    "==": _op_eq, "!=": _op_neq,
    "between": _op_between, "not_between": _op_not_between,
    "crosses_above": _op_crosses_above, "crosses_below": _op_crosses_below,
}


# ── Rule evaluation ────────────────────────────────────────────────

_ALT_DATA_RULE_TYPES = {
    "sentiment_filter",
    "news_heat_filter",
    "funding_filter",
    "onchain_filter",
    "circuit_breaker_filter",
    "structure_signal_filter",
    "ai_growth_filter",
}


def evaluate_rule(df: pd.DataFrame, rule: dict, indicator_cache: dict[str, pd.Series]) -> pd.Series:
    rule_type = rule.get("type", "")
    try:
        if rule_type == "indicator_threshold":
            return _eval_indicator_threshold(df, rule, indicator_cache)
        elif rule_type == "indicator_cross":
            return _eval_indicator_cross(df, rule, indicator_cache)
        elif rule_type in ("volume_filter", "volatility_filter"):
            return _eval_indicator_threshold(df, rule, indicator_cache)
        elif rule_type == "cooldown_filter":
            return pd.Series(True, index=df.index)
        elif rule_type == "manipulation_score_filter":
            return _eval_manipulation_score_filter(df, rule, indicator_cache)
        elif rule_type in _ALT_DATA_RULE_TYPES:
            return _eval_alt_data_filter(df, rule, indicator_cache)
        elif rule_type == "signal_confirmation":
            return _eval_signal_confirmation(df, rule, indicator_cache)
        elif rule_type == "portfolio_exposure_filter":
            return pd.Series(True, index=df.index)
        else:
            logger.warning("unsupported rule type '%s', returning False", rule_type)
            return pd.Series(False, index=df.index)
    except Exception:
        logger.exception("error evaluating rule type '%s'", rule_type)
        return pd.Series(False, index=df.index)


def _eval_manipulation_score_filter(
    df: pd.DataFrame,
    rule: dict,
    cache: dict[str, Any],
) -> pd.Series:
    """Evaluate manipulation_score_filter against DF columns or runtime context.

    Supports ``max_score`` (defensive cap), ``min_score`` (piggyback trigger),
    and ``allowed_stages`` (e.g. ``["accumulate", "markup"]``). Pure OHLCV callers
    without manipulation context keep pass-through behavior.
    """
    max_score = rule.get("max_score")
    min_score = rule.get("min_score")
    allowed_stages = rule.get("allowed_stages")
    policy = rule.get("missing_data_policy", "reject")

    def _score_mask(series: pd.Series) -> pd.Series:
        m = pd.Series(True, index=df.index)
        if max_score is not None:
            m = m & (series <= float(max_score))
        if min_score is not None:
            m = m & (series >= float(min_score))
        return m

    stage_ok = pd.Series(True, index=df.index)
    if allowed_stages:
        if "manipulation_stage" in df.columns:
            stage_ok = df["manipulation_stage"].astype(str).isin(allowed_stages)
        elif "__manipulation_stage__" in cache:
            cur_stage = cache["__manipulation_stage__"]
            if cur_stage is None:
                stage_ok = pd.Series(policy != "reject", index=df.index)
            else:
                stage_ok = pd.Series(str(cur_stage) in allowed_stages, index=df.index)

    if "manipulation_score" in df.columns:
        series = df["manipulation_score"].astype(float)
        if policy == "reject":
            return series.notna() & _score_mask(series) & stage_ok
        return (series.isna() | _score_mask(series)) & stage_ok

    if "__manipulation_score__" in cache:
        score = cache["__manipulation_score__"]
        if score is None:
            return pd.Series(policy != "reject", index=df.index)
        score_val = float(score)
        ok = True
        if max_score is not None:
            ok = ok and (score_val <= float(max_score))
        if min_score is not None:
            ok = ok and (score_val >= float(min_score))
        return pd.Series(ok, index=df.index) & stage_ok

    if cache.get("__runtime_context_injected__") and policy == "reject":
        return pd.Series(False, index=df.index)

    return pd.Series(True, index=df.index) & stage_ok


def _eval_alt_data_filter(
    df: pd.DataFrame,
    rule: dict,
    cache: dict[str, Any],
) -> pd.Series:
    """Evaluate alt-data and platform filter rules against DF columns or runtime context."""
    ind_name = str(rule.get("indicator") or "")
    op = str(rule.get("operator") or ">=")
    val = rule.get("value")
    min_val = rule.get("min_value")
    max_val = rule.get("max_value")
    policy = str(rule.get("missing_data_policy") or "degrade_to_paper_only")
    params = rule.get("params") or {}

    # Keyword gate for breaking news / X hotspots
    keywords = [str(k).strip().lower() for k in (params.get("keywords") or []) if str(k).strip()]
    if keywords and "__hotspot_titles__" in cache:
        titles = [str(t).lower() for t in (cache.get("__hotspot_titles__") or [])]
        if not any(kw in t for t in titles for kw in keywords):
            return pd.Series(False, index=df.index)

    if ind_name and ind_name in df.columns:
        series = df[ind_name].astype(float)
        mask = apply_operator(series, op, value=val, min_value=min_val, max_value=max_val).fillna(False).astype(bool)
        if policy == "reject":
            return series.notna() & mask
        return series.isna() | mask

    alt_ctx = cache.get("__alt_context__") if isinstance(cache.get("__alt_context__"), dict) else {}
    ctx_key = f"__{ind_name}__"
    has_key = ctx_key in cache or ind_name in alt_ctx
    if not has_key:
        if cache.get("__runtime_context_injected__") and policy == "reject":
            return pd.Series(False, index=df.index)
        # Pure OHLCV backtests without alt-data columns keep pass-through compatibility
        return pd.Series(True, index=df.index)

    raw_val = cache[ctx_key] if ctx_key in cache else alt_ctx[ind_name]
    if raw_val is None:
        return pd.Series(policy != "reject", index=df.index)

    scalar_series = pd.Series(float(raw_val), index=df.index)
    return apply_operator(scalar_series, op, value=val, min_value=min_val, max_value=max_val).fillna(False).astype(bool)


def _eval_signal_confirmation(
    df: pd.DataFrame,
    rule: dict,
    cache: dict[str, Any],
) -> pd.Series:
    """Evaluate signal_confirmation against Signal Center / AI runtime context."""
    alt_ctx = cache.get("__alt_context__") if isinstance(cache.get("__alt_context__"), dict) else {}
    has_conf = "__signal_confidence__" in cache or "signal_confidence" in alt_ctx
    if not has_conf:
        return pd.Series(True, index=df.index)
    conf = cache["__signal_confidence__"] if "__signal_confidence__" in cache else alt_ctx.get("signal_confidence")
    if conf is None or float(conf) < float(rule.get("min_confidence", 0.0)):
        return pd.Series(False, index=df.index)
    req_dir = rule.get("required_direction")
    if req_dir:
        actual_dir = cache.get("__signal_direction__") or alt_ctx.get("signal_direction")
        if actual_dir and str(actual_dir).lower() != str(req_dir).lower():
            return pd.Series(False, index=df.index)
    return pd.Series(True, index=df.index)


_TF_TIMEDELTA = {
    "5m": pd.Timedelta(minutes=5),
    "15m": pd.Timedelta(minutes=15),
    "30m": pd.Timedelta(minutes=30),
    "1h": pd.Timedelta(hours=1),
    "2h": pd.Timedelta(hours=2),
    "4h": pd.Timedelta(hours=4),
    "6h": pd.Timedelta(hours=6),
    "12h": pd.Timedelta(hours=12),
    "1d": pd.Timedelta(days=1),
}
_TF_RESAMPLE_RULE = {
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "6h": "6h",
    "12h": "12h",
    "1d": "1D",
}


def _extract_utc_ts(df: pd.DataFrame) -> pd.Series | None:
    if isinstance(df.index, pd.DatetimeIndex):
        dt = df.index.tz_convert("UTC") if df.index.tzinfo else df.index.tz_localize("UTC")
        return pd.Series(dt).dt.as_unit("ns")
    if "timestamp" in df.columns:
        raw = df["timestamp"]
        if pd.api.types.is_numeric_dtype(raw):
            vals = pd.to_numeric(raw, errors="coerce")
            unit = "ms" if vals.dropna().abs().median() > 1e11 else "s"
            dt = pd.to_datetime(vals, unit=unit, utc=True, errors="coerce")
        else:
            dt = pd.to_datetime(raw, utc=True, errors="coerce")
        return pd.Series(dt).dt.as_unit("ns")
    return None


def _compute_htf_aligned(
    base_df: pd.DataFrame,
    name: str,
    base_params: dict[str, Any],
    req_tf: str,
    cache: dict[str, Any],
) -> pd.Series:
    """Compute an indicator on a higher timeframe and align strictly backward by HTF bar close."""
    base_ts = _extract_utc_ts(base_df)
    delta = _TF_TIMEDELTA.get(req_tf)
    if base_ts is None or delta is None or base_ts.isna().all():
        return pd.Series(np.nan, index=base_df.index, dtype=float)

    htf_dfs = cache.get("__htf_dfs__") if isinstance(cache.get("__htf_dfs__"), dict) else {}
    htf_df = htf_dfs.get(req_tf)

    if htf_df is None or htf_df.empty:
        # Causal OHLCV resample from base_df (closed left, labeled left)
        rule = _TF_RESAMPLE_RULE.get(req_tf)
        if not rule:
            return pd.Series(np.nan, index=base_df.index, dtype=float)
        work = base_df[["open", "high", "low", "close", "volume"]].copy()
        work.index = pd.DatetimeIndex(base_ts)
        work = work.sort_index()
        htf_df = work.resample(rule, closed="left", label="left").agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }).dropna(subset=["close"])

    htf_ts = _extract_utc_ts(htf_df)
    if htf_ts is None or htf_df.empty or htf_ts.isna().all():
        return pd.Series(np.nan, index=base_df.index, dtype=float)

    htf_vals = compute_indicator(htf_df, name, base_params)
    right = pd.DataFrame({
        "_avail_ts": (htf_ts + delta).dt.as_unit("ns").to_numpy(),
        "_val": pd.to_numeric(htf_vals, errors="coerce").to_numpy(),
    }).dropna(subset=["_avail_ts"]).sort_values("_avail_ts")
    if right.empty:
        return pd.Series(np.nan, index=base_df.index, dtype=float)

    left = pd.DataFrame({
        "_ts": base_ts.to_numpy(),
        "_pos": np.arange(len(base_df)),
    }).sort_values("_ts")
    merged = pd.merge_asof(
        left,
        right,
        left_on="_ts",
        right_on="_avail_ts",
        direction="backward",
    ).sort_values("_pos")
    return pd.Series(merged["_val"].to_numpy(), index=base_df.index, dtype=float)


def _get_indicator(df: pd.DataFrame, name: str, params: dict,
                   cache: dict[str, Any]) -> pd.Series:
    p = params if isinstance(params, dict) else {}
    key_parts = tuple(sorted((str(k), repr(v)) for k, v in p.items()))
    key = f"{name}_{hash(key_parts)}"
    if key not in cache:
        req_tf = str(p.get("timeframe") or "").strip()
        base_tf = str(cache.get("__base_timeframe__") or "").strip()
        base_params = {k: v for k, v in p.items() if k not in ("timeframe", "multiplier")}
        if req_tf and req_tf != base_tf:
            series = _compute_htf_aligned(df, name, base_params, req_tf, cache)
        else:
            series = compute_indicator(df, name, base_params)
        mult = p.get("multiplier")
        if mult is not None:
            try:
                series = series * float(mult)
            except (TypeError, ValueError):
                pass
        cache[key] = series
    return cache[key]


def _eval_indicator_threshold(df: pd.DataFrame, rule: dict,
                              cache: dict[str, pd.Series]) -> pd.Series:
    ind_name = rule.get("indicator", "")
    params = rule.get("params", {})
    series = _get_indicator(df, ind_name, params, cache)

    rhs_ind = rule.get("rhs_indicator")
    other_series = (
        _get_indicator(df, rhs_ind, rule.get("rhs_params", {}), cache)
        if rhs_ind
        else None
    )

    op = rule.get("operator", "")
    result = apply_operator(
        series, op,
        value=rule.get("value"),
        min_value=rule.get("min_value"),
        max_value=rule.get("max_value"),
        other_series=other_series,
    )
    return result.fillna(False).astype(bool)


def _eval_indicator_cross(df: pd.DataFrame, rule: dict,
                          cache: dict[str, pd.Series]) -> pd.Series:
    ind_a = _get_indicator(df, rule.get("indicator", ""), rule.get("params", {}), cache)
    ind_b = _get_indicator(df, rule.get("cross_indicator", ""), rule.get("cross_params", {}), cache)
    direction = rule.get("direction", "crosses_above")
    result = apply_operator(ind_a, direction, other_series=ind_b)
    return result.fillna(False).astype(bool)


# ── Group / Filter evaluation ──────────────────────────────────────

def evaluate_group(df: pd.DataFrame, group: dict,
                   indicator_cache: dict[str, pd.Series]) -> pd.Series:
    logic = group.get("logic", "AND")
    rules = group.get("rules", [])
    if not rules:
        return pd.Series(False, index=df.index)

    results = [evaluate_rule(df, r, indicator_cache) for r in rules]

    if logic == "AND":
        combined = results[0]
        for r in results[1:]:
            combined = combined & r
        return combined
    else:
        combined = results[0]
        for r in results[1:]:
            combined = combined | r
        return combined


def evaluate_filters(df: pd.DataFrame, filters: list[dict],
                     indicator_cache: dict[str, pd.Series]) -> pd.Series:
    if not filters:
        return pd.Series(True, index=df.index)
    results = [evaluate_rule(df, f, indicator_cache) for f in filters]
    combined = results[0]
    for r in results[1:]:
        combined = combined & r
    return combined


# ── Top-level evaluate ──────────────────────────────────────────────

def compute_all_indicators(
    df: pd.DataFrame,
    rules_dict: dict,
    *,
    base_timeframe: str | None = None,
    htf_dfs: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    cache: dict[str, Any] = {}
    if base_timeframe:
        cache["__base_timeframe__"] = base_timeframe
    if htf_dfs:
        cache["__htf_dfs__"] = htf_dfs
    all_rules = []
    entry = rules_dict.get("entry") or rules_dict.get("entry_logic") or {}
    exit_ = rules_dict.get("exit") or rules_dict.get("exit_logic") or {}
    short_entry = rules_dict.get("short_entry") or rules_dict.get("short_entry_logic") or {}
    short_exit = rules_dict.get("short_exit") or rules_dict.get("short_exit_logic") or {}
    all_rules.extend(entry.get("rules", []))
    all_rules.extend(exit_.get("rules", []))
    all_rules.extend(short_entry.get("rules", []))
    all_rules.extend(short_exit.get("rules", []))
    all_rules.extend(rules_dict.get("filters", []))

    for rule in all_rules:
        ind = rule.get("indicator")
        params = rule.get("params", {})
        if ind:
            _get_indicator(df, ind, params, cache)
        cross_ind = rule.get("cross_indicator")
        cross_params = rule.get("cross_params", {})
        if cross_ind:
            _get_indicator(df, cross_ind, cross_params, cache)
        rhs_ind = rule.get("rhs_indicator")
        rhs_params = rule.get("rhs_params", {})
        if rhs_ind:
            _get_indicator(df, rhs_ind, rhs_params, cache)

    return cache

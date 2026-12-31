"""APEX 512-Perp Cold-Coin Monster Rider Engine (`apex_512_monster_4h`).

Implements the zero-survivorship-bias Binance 512-perp 4h cold-awakening strategy:
  - Two-stage full-market scan (batch 24h ticker + funding + spot-set -> 4h klines with Taker Buy Quote Volume)
  - Causal entry: Pre-7d daily QV <= $8M, 4h QV >= $2M & >= 10x median, Vol >= 5x SMA20,
    7d high breakout, close > EMA120, EMA9 > EMA21 > EMA42, cpos >= 0.65, r4h >= +5%,
    CVD_24h >= 0 (net aggressive buying), funding <= +0.05%
  - Live free Binance microstructure shield: hard-block retail FOMO traps (global_ls > 2.0),
    boost Perp-Only (No Binance Spot) + Smart/Retail scissors (top_ls / global_ls >= 1.5) + OI 24h >= +30%
  - Market sentiment gate: Alt 7d breadth <= 50%, BTC 7d >= -3%, BTC 24h >= -4%
  - Anti-wick exit architecture: -10.5% hard intrabar SL (via Paper MTM), 3x/6x/11x/20x/50x
    partial limit ladder + breakeven lock, progressive 4h-close climax trail (-28%/-24%/-18%/-15%),
    FR_EXH negative-funding exhaustion exit, and 40h dud eviction.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.paper_signal_service import round_price
from app.services.risk_rules_service import RiskRulesService
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)

APEX_EXCLUDED_SYMBOLS = frozenset({
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT",
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "USDPUSDT", "BUSDUSDT", "USDEUSDT",
})

DEFAULT_APEX_LADDER: list[tuple[float, float]] = [
    (2.0, 0.15),   # 3x (+200%) -> sell 15% + lock breakeven
    (5.0, 0.25),   # 6x (+500%) -> sell 25%
    (10.0, 0.25),  # 11x (+1000%) -> sell 25%
    (19.0, 0.20),  # 20x (+1900%) -> sell 20%
    (49.0, 0.10),  # 50x (+4900%) -> sell 10% (5% moonbag rides climax trail)
]

# Lightweight process-level caches to stay far below Binance REST weight limits
_SPOT_CACHE_TS: float = 0.0
_SPOT_SYMBOLS: set[str] = set()
_FAPI_CRYPTO_CACHE_TS: float = 0.0
_FAPI_CRYPTO_SYMBOLS: set[str] = set()
_BATCH_CACHE_TS: float = 0.0
_BATCH_CACHE_DATA: dict[str, Any] = {}
_BREADTH_CACHE_TS: float = 0.0
_BREADTH_CACHE_VAL: float = 0.35


def is_pure_crypto_fapi_symbol_info(sym_info: dict[str, Any]) -> bool:
    """Return True ONLY for pure Crypto USDT-M perpetuals (excludes all Binance TradFi stock/commodity/FX perps)."""
    if not isinstance(sym_info, dict):
        return False
    if str(sym_info.get("status") or "").upper() != "TRADING":
        return False
    if str(sym_info.get("quoteAsset") or "").upper() != "USDT":
        return False
    if str(sym_info.get("contractType") or "").upper() != "PERPETUAL":
        return False
    underlying = str(sym_info.get("underlyingType") or "").upper()
    if underlying and underlying != "COIN":
        return False
    subtypes = sym_info.get("underlyingSubType") or []
    if isinstance(subtypes, list):
        lowered = {str(x).strip().lower() for x in subtypes}
        if lowered & {"tradfi", "pre-ipo", "equity", "stock", "commodity", "forex", "fx", "index"}:
            return False
    return True


def fetch_binance_crypto_perp_symbols_sync() -> set[str]:
    """Fetch & cache (6h) the exact set of pure Crypto USDT-M perpetual symbols from Binance fapi exchangeInfo."""
    global _FAPI_CRYPTO_CACHE_TS, _FAPI_CRYPTO_SYMBOLS
    now = time.monotonic()
    if _FAPI_CRYPTO_SYMBOLS and (now - _FAPI_CRYPTO_CACHE_TS) < 6 * 3600:
        return _FAPI_CRYPTO_SYMBOLS
    try:
        data = _http_get_json("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout_s=10.0)
        if isinstance(data, dict) and isinstance(data.get("symbols"), list):
            syms = {
                str(s["symbol"]).upper()
                for s in data["symbols"]
                if is_pure_crypto_fapi_symbol_info(s)
            }
            if syms:
                _FAPI_CRYPTO_SYMBOLS = syms
                _FAPI_CRYPTO_CACHE_TS = now
    except Exception as exc:
        logger.debug("Binance fapi crypto-perp allowlist fetch skipped: %s", exc)
    return _FAPI_CRYPTO_SYMBOLS


def _to_slash_symbol(binance_sym: str) -> str:
    s = binance_sym.strip().upper().replace("/", "").replace("-", "")
    if s.endswith("USDT") and len(s) > 4:
        return f"{s[:-4]}/USDT"
    return s


def _to_binance_symbol(symbol: str) -> str:
    clean = symbol.strip().upper().split(":")[0]
    return clean.replace("/", "").replace("-", "")


def _http_get_json(url: str, timeout_s: float = 10.0) -> Any:
    ctx = client_ssl_context()
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout_s, context=ctx) as resp:
        if getattr(resp, "status", 200) != 200:
            return None
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Pure, Deterministic Signal / Exit / Scoring Functions (100% Unit-Testable)
# ---------------------------------------------------------------------------

def evaluate_apex_4h_entry(
    df: pd.DataFrame,
    *,
    funding_rate: float = 0.0,
    pre_qv_max_m: float = 8.0,
    min_qv_4h: float = 2_000_000.0,
    min_surge: float = 10.0,
    min_vol_mult: float = 5.0,
    min_cpos: float = 0.65,
    min_r4h: float = 0.05,
    max_fr: float = 0.0005,
    require_cvd_pos: bool = True,
    eval_idx: int = -2,
) -> dict[str, Any]:
    """Evaluate exact APEX 4h cold-coin awakening entry on a closed 4h OHLCV+tqv DataFrame."""
    if df is None or len(df) < 125:
        return {"signal": False, "reason": "insufficient_bars"}

    o = df["open"].astype(float).values
    h = df["high"].astype(float).values
    l = df["low"].astype(float).values
    c = df["close"].astype(float).values
    v = df["volume"].astype(float).values
    qv = (
        df["quote_volume"].astype(float).values
        if "quote_volume" in df.columns
        else (c * v)
    )
    tqv = (
        df["taker_buy_quote_volume"].astype(float).values
        if "taker_buy_quote_volume" in df.columns
        else (qv * 0.5)
    )

    k = eval_idx if eval_idx >= 0 else len(df) + eval_idx
    if k < 45 or k >= len(df):
        return {"signal": False, "reason": "invalid_eval_idx"}

    cs = pd.Series(c)
    hs = pd.Series(h)
    vs = pd.Series(v)
    qvs = pd.Series(qv)

    ema9 = cs.ewm(span=9, adjust=False).mean().values
    ema21 = cs.ewm(span=21, adjust=False).mean().values
    ema42 = cs.ewm(span=42, adjust=False).mean().values
    ema120 = cs.ewm(span=120, adjust=False).mean().values
    hi42 = hs.shift(1).rolling(42).max().values
    qvm42 = qvs.shift(1).rolling(42).median().values
    vsma20 = vs.shift(1).rolling(20).mean().values

    bar_ts = str(df["timestamp"].iloc[k]) if "timestamp" in df.columns else str(k)
    close_px = float(c[k])
    open_px = float(o[k])
    high_px = float(h[k])
    low_px = float(l[k])
    qv_now = float(qv[k])
    qvm = float(qvm42[k]) if not np.isnan(qvm42[k]) else 0.0
    vsma = float(vsma20[k]) if not np.isnan(vsma20[k]) else 0.0
    hi_prev = float(hi42[k]) if not np.isnan(hi42[k]) else float("inf")
    e120 = float(ema120[k]) if not np.isnan(ema120[k]) else float("inf")

    pre_qv_d_m = (qvm * 6.0) / 1e6
    surge = (qv_now / qvm) if qvm > 0 else 0.0
    vmult = (float(v[k]) / vsma) if vsma > 0 else 0.0
    r4h = (close_px / open_px - 1.0) if open_px > 0 else 0.0
    cpos = (close_px - low_px) / max(high_px - low_px, 1e-12)

    # 24h (6 bars) Cumulative Volume Delta normalized by 24h quote volume
    w_start = max(0, k - 5)
    delta_24h = float(np.sum(2.0 * tqv[w_start : k + 1] - qv[w_start : k + 1]))
    qv_24h_sum = float(np.sum(qv[w_start : k + 1]))
    cvd_24h_ratio = delta_24h / max(qv_24h_sum, 1.0)

    metrics = {
        "bar_ts": bar_ts,
        "close": close_px,
        "ema9": float(ema9[k]),
        "pre_qv_d_m": round(pre_qv_d_m, 3),
        "qv_4h_m": round(qv_now / 1e6, 3),
        "surge": round(surge, 2),
        "vmult": round(vmult, 2),
        "r4h": round(r4h, 4),
        "cpos": round(cpos, 3),
        "cvd_24h": round(cvd_24h_ratio, 4),
        "funding_rate": round(float(funding_rate), 6),
    }

    if funding_rate > max_fr:
        return {"signal": False, "reason": "crowded_funding", **metrics}
    if qvm <= 0 or pre_qv_d_m > pre_qv_max_m:
        return {"signal": False, "reason": "not_cold_coin", **metrics}
    if qv_now < min_qv_4h:
        return {"signal": False, "reason": "low_4h_qv", **metrics}
    if surge < min_surge:
        return {"signal": False, "reason": "low_qv_surge", **metrics}
    if vmult < min_vol_mult:
        return {"signal": False, "reason": "low_vol_mult", **metrics}
    if close_px <= hi_prev:
        return {"signal": False, "reason": "no_7d_breakout", **metrics}
    if not (ema9[k] > ema21[k] > ema42[k] and close_px > e120):
        return {"signal": False, "reason": "weak_ema_structure", **metrics}
    if cpos < min_cpos or r4h < min_r4h:
        return {"signal": False, "reason": "weak_candle_body", **metrics}
    if require_cvd_pos and cvd_24h_ratio < 0.0:
        return {"signal": False, "reason": "negative_cvd_24h", **metrics}

    return {"signal": True, "reason": "apex_cold_breakout", **metrics}


def score_apex_candidate(
    *,
    is_perp_only: bool,
    surge: float,
    oi_24h_pct: float | None = None,
    top_ls: float | None = None,
    ret_ls: float | None = None,
    max_retail_ls: float = 2.0,
) -> tuple[bool, str | None, float]:
    """Apply live microstructure trap filter and compute priority score."""
    if ret_ls is not None and ret_ls > max_retail_ls:
        return False, f"retail_fomo_trap(ret_ls={ret_ls:.2f}>{max_retail_ls})", 0.0

    score = float(surge)
    if is_perp_only:
        score += 1000.0
    if top_ls is not None and ret_ls is not None and ret_ls > 0:
        scissors = top_ls / max(ret_ls, 0.05)
        if scissors >= 1.50:
            score += 500.0
        elif scissors >= 1.20:
            score += 200.0
    if oi_24h_pct is not None and oi_24h_pct >= 30.0:
        score += 250.0
    return True, None, round(score, 2)


def evaluate_apex_position_step(
    pos_state: dict[str, Any],
    *,
    live_price: float,
    closed_bar_high: float | None = None,
    closed_bar_close: float | None = None,
    closed_bar_ema9: float | None = None,
    closed_bar_ts: str | None = None,
    funding_rate: float | None = None,
    ladder: list[tuple[float, float]] | None = None,
    dud_bars: int = 10,
) -> dict[str, Any]:
    """Evaluate resting limit ladder (every tick) + 4h-close anti-wick exits (once per closed 4h bar)."""
    st = dict(pos_state)
    ep = float(st.get("entry_price") or 0.0)
    if ep <= 0 or live_price <= 0:
        return {"ladder_fills": [], "full_exit": False, "exit_reason": None, "exit_price": None, "updated_state": st}

    rungs = ladder if ladder is not None else DEFAULT_APEX_LADDER
    lad_done = list(st.get("lad_done") or [False] * len(rungs))
    if len(lad_done) < len(rungs):
        lad_done.extend([False] * (len(rungs) - len(lad_done)))

    peak_h = max(float(st.get("peak_h") or ep), live_price, float(closed_bar_high or 0.0))
    peak_c = float(st.get("peak_c") or ep)
    min_fr = float(st.get("min_fr") if st.get("min_fr") is not None else 0.0)
    if funding_rate is not None and funding_rate < min_fr:
        min_fr = float(funding_rate)
    be_lock = bool(st.get("be_lock", False))
    bars_held = int(st.get("bars_held") or 0)
    last_bar_ts = st.get("last_bar_ts")

    # 1. Check resting limit sell ladder against live/high peak (fills deterministically on blow-off spikes!)
    ladder_fills: list[dict[str, Any]] = []
    for idx, (g_thr, frac) in enumerate(rungs):
        if not lad_done[idx] and ((peak_h - ep) / ep) >= g_thr:
            lad_done[idx] = True
            fill_px = round_price(ep * (1.0 + g_thr))
            ladder_fills.append({"rung_idx": idx, "gain_thr": g_thr, "fraction": frac, "fill_price": fill_px})
            if idx == 0 or g_thr >= 1.0:
                be_lock = True

    st["peak_h"] = peak_h
    st["min_fr"] = min_fr
    st["lad_done"] = lad_done
    st["be_lock"] = be_lock

    # 2. 4h closed-bar anti-wick exit checks (only run once when a new 4h bar closes!)
    full_exit = False
    exit_reason: str | None = None
    exit_price: float | None = None

    if closed_bar_close is not None and closed_bar_close > 0 and closed_bar_ts and closed_bar_ts != last_bar_ts:
        bars_held += 1
        last_bar_ts = closed_bar_ts
        if closed_bar_close > peak_c:
            peak_c = float(closed_bar_close)
        pk_c_g = (peak_c - ep) / ep
        pk_h_g = (peak_h - ep) / ep

        # (a) FR_EXH: Negative-funding short-squeeze exhaustion above 2.8x
        if (
            pk_h_g >= 1.8
            and min_fr <= -0.0015
            and funding_rate is not None
            and funding_rate >= -0.0002
            and closed_bar_ema9 is not None
            and closed_bar_close < closed_bar_ema9
        ):
            full_exit = True
            exit_reason = "apex_fr_exhaustion"
            exit_price = float(closed_bar_close)
        # (b) Breakeven floor after 3x ladder fills
        elif be_lock and closed_bar_close <= ep * 1.02:
            full_exit = True
            exit_reason = "apex_breakeven_floor"
            exit_price = float(closed_bar_close)
        # (c) ProgClimax: 4-tier progressive anti-A-shape 4h close trail
        elif pk_c_g >= 11.0 and closed_bar_close <= peak_c * 0.85:
            full_exit = True
            exit_reason = "apex_mega_climax_15pct"
            exit_price = float(closed_bar_close)
        elif pk_c_g >= 5.0 and closed_bar_close <= peak_c * 0.82:
            full_exit = True
            exit_reason = "apex_climax_18pct"
            exit_price = float(closed_bar_close)
        elif pk_c_g >= 2.0 and closed_bar_close <= peak_c * 0.76:
            full_exit = True
            exit_reason = "apex_mid_trail_24pct"
            exit_price = float(closed_bar_close)
        elif pk_c_g >= 0.35 and closed_bar_close <= peak_c * 0.72:
            full_exit = True
            exit_reason = "apex_4h_trail_28pct"
            exit_price = float(closed_bar_close)
        # (d) 40h (10 x 4h) zombie dud eviction
        elif bars_held >= dud_bars and pk_h_g < 0.10:
            full_exit = True
            exit_reason = "apex_dud_40h"
            exit_price = float(closed_bar_close)

        st["peak_c"] = peak_c
        st["bars_held"] = bars_held
        st["last_bar_ts"] = last_bar_ts

    return {
        "ladder_fills": ladder_fills,
        "full_exit": full_exit,
        "exit_reason": exit_reason,
        "exit_price": exit_price,
        "updated_state": st,
    }


# ---------------------------------------------------------------------------
# Live Binance Futures Public Data Feed Helpers (Zero API Key, Bounded Cost)
# ---------------------------------------------------------------------------

def _fetch_binance_spot_symbols_sync() -> set[str]:
    global _SPOT_CACHE_TS, _SPOT_SYMBOLS
    now = time.monotonic()
    if _SPOT_SYMBOLS and (now - _SPOT_CACHE_TS) < 6 * 3600:
        return _SPOT_SYMBOLS
    data = _http_get_json("https://api.binance.com/api/v3/exchangeInfo", timeout_s=10.0)
    if isinstance(data, dict) and isinstance(data.get("symbols"), list):
        syms = {
            str(s["symbol"]).upper()
            for s in data["symbols"]
            if s.get("status") == "TRADING" and s.get("quoteAsset") == "USDT"
        }
        if syms:
            _SPOT_SYMBOLS = syms
            _SPOT_CACHE_TS = now
    return _SPOT_SYMBOLS


def _fetch_binance_fapi_batch_sync() -> dict[str, Any]:
    global _BATCH_CACHE_TS, _BATCH_CACHE_DATA
    now = time.monotonic()
    if _BATCH_CACHE_DATA and (now - _BATCH_CACHE_TS) < 45.0:
        return _BATCH_CACHE_DATA

    tickers = _http_get_json("https://fapi.binance.com/fapi/v1/ticker/24hr", timeout_s=10.0)
    premiums = _http_get_json("https://fapi.binance.com/fapi/v1/premiumIndex", timeout_s=10.0)
    spot_set = _fetch_binance_spot_symbols_sync()
    crypto_perp_set = fetch_binance_crypto_perp_symbols_sync()

    fr_map: dict[str, float] = {}
    mark_map: dict[str, float] = {}
    if isinstance(premiums, list):
        for p in premiums:
            sym = str(p.get("symbol") or "").upper()
            if not sym.endswith("USDT"):
                continue
            if crypto_perp_set and sym not in crypto_perp_set:
                continue
            try:
                fr_map[sym] = float(p.get("lastFundingRate") or 0.0)
                mark_map[sym] = float(p.get("markPrice") or 0.0)
            except (TypeError, ValueError):
                continue

    ticker_map: dict[str, dict[str, float]] = {}
    all_crypto_tickers: dict[str, dict[str, float]] = {}
    _stables = {"USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "USDPUSDT", "BUSDUSDT", "USDEUSDT"}
    if isinstance(tickers, list):
        for t in tickers:
            sym = str(t.get("symbol") or "").upper()
            if not sym.endswith("USDT") or sym in _stables:
                continue
            # Strictly exclude all 269+ Binance TradFi stock/commodity/FX/Pre-IPO contracts (e.g. CYPHUSDT, TSLAUSDT)
            if crypto_perp_set and sym not in crypto_perp_set:
                continue
            try:
                rec = {
                    "last": float(t.get("lastPrice") or 0.0),
                    "qv_24h": float(t.get("quoteVolume") or 0.0),
                    "chg_24h_pct": float(t.get("priceChangePercent") or 0.0),
                }
                all_crypto_tickers[sym] = rec
                if sym not in APEX_EXCLUDED_SYMBOLS:
                    ticker_map[sym] = rec
            except (TypeError, ValueError):
                continue

    payload = {
        "tickers": ticker_map,
        "all_crypto_tickers": all_crypto_tickers,
        "funding": fr_map,
        "marks": mark_map,
        "spot_set": spot_set,
        "crypto_perp_set": crypto_perp_set,
    }
    if ticker_map:
        _BATCH_CACHE_DATA = payload
        _BATCH_CACHE_TS = now
    return payload


def _fetch_binance_4h_df_sync(binance_sym: str, limit: int = 140) -> pd.DataFrame | None:
    rows = _http_get_json(
        f"https://fapi.binance.com/fapi/v1/klines?symbol={binance_sym}&interval=4h&limit={limit}",
        timeout_s=10.0,
    )
    if not isinstance(rows, list) or len(rows) < 20:
        return None
    df = pd.DataFrame(
        rows,
        columns=["timestamp", "open", "high", "low", "close", "volume", "ct", "quote_volume", "n", "tbv", "taker_buy_quote_volume", "ig"],
    )
    for col in ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_quote_volume"):
        df[col] = df[col].astype(float)
    df["timestamp"] = df["timestamp"].astype(np.int64)
    return df[["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "taker_buy_quote_volume"]]


def _fetch_binance_microstructure_sync(binance_sym: str) -> dict[str, float | None]:
    """Fetch free live Binance 4h OI change, Top Trader L/S, and Global Retail L/S."""
    out: dict[str, float | None] = {"oi_24h_pct": None, "top_ls": None, "ret_ls": None}
    try:
        oi = _http_get_json(
            f"https://fapi.binance.com/futures/data/openInterestHist?symbol={binance_sym}&period=4h&limit=8",
            timeout_s=8.0,
        )
        if isinstance(oi, list) and len(oi) >= 2:
            now_v = float(oi[-1]["sumOpenInterestValue"])
            prev_v = float(oi[max(0, len(oi) - 7)]["sumOpenInterestValue"])
            if prev_v > 0:
                out["oi_24h_pct"] = round((now_v / prev_v - 1.0) * 100.0, 2)
    except Exception:
        pass
    try:
        top = _http_get_json(
            f"https://fapi.binance.com/futures/data/topLongShortPositionRatio?symbol={binance_sym}&period=4h&limit=2",
            timeout_s=8.0,
        )
        if isinstance(top, list) and top:
            out["top_ls"] = round(float(top[-1]["longShortRatio"]), 3)
    except Exception:
        pass
    try:
        glb = _http_get_json(
            f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={binance_sym}&period=4h&limit=2",
            timeout_s=8.0,
        )
        if isinstance(glb, list) and glb:
            out["ret_ls"] = round(float(glb[-1]["longShortRatio"]), 3)
    except Exception:
        pass
    return out


async def _compute_alt_breadth_4h(ticker_map: dict[str, dict[str, float]]) -> float:
    """Compute causal 7-day altcoin breadth (% of stratified 48-alt sample trading above 4h EMA42)."""
    global _BREADTH_CACHE_TS, _BREADTH_CACHE_VAL
    now = time.monotonic()
    if (now - _BREADTH_CACHE_TS) < 1200.0:  # refresh every 20 minutes
        return _BREADTH_CACHE_VAL

    ranked = sorted(ticker_map.items(), key=lambda kv: kv[1].get("qv_24h", 0.0), reverse=True)
    if not ranked:
        return _BREADTH_CACHE_VAL
    # Stratified sample across liquid + mid + cold altcoins (48 coins)
    step = max(1, len(ranked) // 48)
    sample_syms = [s for s, _ in ranked[::step][:48]]
    sem = asyncio.Semaphore(8)

    async def _check_one(bsym: str) -> bool | None:
        async with sem:
            try:
                df = await asyncio.to_thread(_fetch_binance_4h_df_sync, bsym, 60)
                if df is None or len(df) < 45:
                    return None
                c = df["close"].values
                ema42 = pd.Series(c).ewm(span=42, adjust=False).mean().values
                return bool(c[-2] > ema42[-2])
            except Exception:
                return None

    results = await asyncio.gather(*(_check_one(s) for s in sample_syms))
    valid = [r for r in results if r is not None]
    if len(valid) >= 15:
        _BREADTH_CACHE_VAL = round(sum(1 for x in valid if x) / len(valid), 4)
        _BREADTH_CACHE_TS = now
    return _BREADTH_CACHE_VAL


# ---------------------------------------------------------------------------
# Main Engine Class
# ---------------------------------------------------------------------------

class ApexMonsterEngine:
    """Executes APEX 512-Perp 4h Cold-Coin Monster Rider deployments."""

    async def evaluate_deployment(
        self,
        db: Session,
        deployment: StrategyDeployment,
        *,
        runner: Any,
        dry_evaluate: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        dsl = deployment.dsl_snapshot or {}
        apex_cfg = dsl.get("apex_config") if isinstance(dsl.get("apex_config"), dict) else {}

        # 1. Pre-trade firewall check for live/broker modes
        if deployment.execution_mode != "paper":
            fw_state = await AccountRiskFirewall().check("default", tenant_id=deployment.tenant_id)
            if not fw_state.allowed:
                deployment.last_evaluated_at = now
                deployment.last_error = f"Risk firewall blocked: {fw_state.reason_code}"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": fw_state.reason_code}
            rules = RiskRulesService().get_effective(db, tenant_id=deployment.tenant_id)
            if rules.kill_switch_active:
                deployment.last_evaluated_at = now
                deployment.last_error = "Kill switch active"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": "kill_switch_active"}

        sidecar_meta = dict(deployment.sidecar_metadata or {})
        apex_state = dict(sidecar_meta.get("apex_state") or {})
        pos_states: dict[str, dict[str, Any]] = dict(apex_state.get("positions") or {})
        cooldowns: dict[str, str] = dict(apex_state.get("cooldowns") or {})
        last_scan_bar_ts: str | None = apex_state.get("last_scan_bar_ts")

        open_positions = runner._load_open_positions(db, deployment, sidecar_meta)
        max_positions = max(1, int(deployment.max_open_positions or 10))
        eff_leverage, eff_margin_mode = runner._resolve_leverage(dsl, sidecar_meta)

        # Parse ladder config
        raw_ladder = apex_cfg.get("ladder")
        ladder: list[tuple[float, float]] = (
            [(float(x[0]), float(x[1])) for x in raw_ladder]
            if isinstance(raw_ladder, list) and raw_ladder
            else list(DEFAULT_APEX_LADDER)
        )
        sl_pct = max(0.03, min(float(apex_cfg.get("sl_pct") or 0.105), 0.25))
        dud_bars = max(4, int(apex_cfg.get("dud_bars") or 10))
        max_breadth = float(apex_cfg.get("max_breadth") or 0.50)
        min_btc_r7d = float(apex_cfg.get("min_btc_r7d") or -0.03)
        min_btc_r24 = float(apex_cfg.get("min_btc_r24") or -0.04)
        perp_weight = float(apex_cfg.get("perp_only_weight") or 1.35)
        spot_weight = float(apex_cfg.get("has_spot_weight") or 0.70)
        max_retail_ls = float(apex_cfg.get("max_retail_ls") or 2.0)

        # 2. Fetch batch Binance Futures snapshot + BTC 4h klines
        batch = await asyncio.to_thread(_fetch_binance_fapi_batch_sync)
        ticker_map: dict[str, dict[str, float]] = batch.get("tickers") or {}
        fr_map: dict[str, float] = batch.get("funding") or {}
        spot_set: set[str] = batch.get("spot_set") or set()
        crypto_perp_set: set[str] = batch.get("crypto_perp_set") or set()

        btc_df = await asyncio.to_thread(_fetch_binance_4h_df_sync, "BTCUSDT", 55)
        if btc_df is None or len(btc_df) < 45:
            deployment.last_evaluated_at = now
            deployment.last_error = "APEX: failed to fetch BTCUSDT 4h reference klines"
            db.flush()
            return {"deployment_id": deployment.id, "status": "skipped", "reason": "btc_data_unavailable"}

        btc_c = btc_df["close"].values
        current_4h_bar_ts = str(btc_df["timestamp"].iloc[-2])
        btc_r24 = float(btc_c[-2] / btc_c[-8] - 1.0)
        btc_r7d = float(btc_c[-2] / btc_c[-44] - 1.0)
        alt_breadth = await _compute_alt_breadth_4h(ticker_map)

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"

        # Prune closed positions from apex_state
        for s_old in list(pos_states.keys()):
            if s_old not in open_positions:
                pos_states.pop(s_old, None)

        # 3. Manage ALL open positions FIRST (resting limit ladder every tick + 4h-close anti-wick exits)
        sem = asyncio.Semaphore(8)

        async def _fetch_open_df(sym: str) -> tuple[str, pd.DataFrame | None]:
            async with sem:
                df_o = await asyncio.to_thread(_fetch_binance_4h_df_sync, _to_binance_symbol(sym), 60)
                return sym, df_o

        open_dfs = dict(await asyncio.gather(*(_fetch_open_df(s) for s in list(open_positions.keys()))))
        for sym, held in list(open_positions.items()):
            bsym = _to_binance_symbol(sym)
            tk = ticker_map.get(bsym) or {}
            df_o = open_dfs.get(sym)
            live_px = float(tk.get("last") or 0.0)
            if live_px <= 0 and df_o is not None and len(df_o) > 0:
                live_px = float(df_o["close"].iloc[-1])

            # Auto-evict any legacy non-crypto TradFi stock/commodity contract (e.g. CYPH/USDT)
            if crypto_perp_set and bsym not in crypto_perp_set and not dry_evaluate:
                evict_px = live_px if live_px > 0 else float(held.get("entry_price") or 0.0)
                if evict_px > 0:
                    try:
                        res = await runner._execute_order(
                            db,
                            deployment=deployment,
                            symbol=sym,
                            side="sell",
                            qty=float(held.get("qty") or 0.0),
                            price=evict_px,
                            stop_loss=None,
                            take_profit=None,
                            reduce_only=True,
                            leverage=eff_leverage,
                            margin_mode=eff_margin_mode,
                        )
                        open_positions.pop(sym, None)
                        pos_states.pop(sym, None)
                        deployment.total_orders = int(deployment.total_orders or 0) + 1
                        rpnl = float((res or {}).get("realized_pnl") or 0.0)
                        deployment.realized_pnl = round(float(deployment.realized_pnl or 0.0) + rpnl, 2)
                        actions.append({
                            "symbol": sym,
                            "action": "exit_non_crypto_tradfi",
                            "reason": "tradfi_stock_contract_excluded",
                            "price": evict_px,
                            "realized_pnl": rpnl,
                            "executed": True,
                        })
                    except Exception as exc:
                        logger.warning("Failed to evict TradFi position %s: %s", sym, exc)
                continue

            if live_px <= 0:
                continue

            closed_h = float(df_o["high"].iloc[-2]) if (df_o is not None and len(df_o) >= 3) else None
            closed_c = float(df_o["close"].iloc[-2]) if (df_o is not None and len(df_o) >= 3) else None
            closed_ts = str(df_o["timestamp"].iloc[-2]) if (df_o is not None and len(df_o) >= 3) else None
            closed_ema9 = (
                float(df_o["close"].ewm(span=9, adjust=False).mean().iloc[-2])
                if (df_o is not None and len(df_o) >= 12)
                else None
            )
            cur_fr = fr_map.get(bsym)

            st = pos_states.get(sym) or {
                "entry_price": float(held["entry_price"]),
                "init_qty": float(held["qty"]),
                "init_size_usdt": float(held["size_usdt"]),
                "peak_h": float(held["entry_price"]),
                "peak_c": float(held["entry_price"]),
                "min_fr": float(cur_fr or 0.0),
                "lad_done": [False] * len(ladder),
                "be_lock": False,
                "bars_held": 0,
                "last_bar_ts": None,
            }

            step = evaluate_apex_position_step(
                st,
                live_price=live_px,
                closed_bar_high=closed_h,
                closed_bar_close=closed_c,
                closed_bar_ema9=closed_ema9,
                closed_bar_ts=closed_ts,
                funding_rate=cur_fr,
                ladder=ladder,
                dud_bars=dud_bars,
            )
            was_be_locked = bool(st.get("be_lock", False))
            pos_states[sym] = step["updated_state"]

            # Execute resting limit sell ladder partial trims
            rem_qty = float(held["qty"])
            init_qty = float(st.get("init_qty") or rem_qty)
            for fill in step["ladder_fills"]:
                trim_qty = round(min(rem_qty, init_qty * float(fill["fraction"])), 8)
                if trim_qty <= 0:
                    continue
                last_sig_label = f"ladder_tp:{sym}:{int((fill['gain_thr'] + 1))}x"
                if dry_evaluate:
                    actions.append({"symbol": sym, "action": "ladder_tp", **fill, "qty": trim_qty, "executed": False})
                    continue
                try:
                    res = await runner._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side="sell",
                        qty=trim_qty,
                        price=float(fill["fill_price"]),
                        stop_loss=None,
                        take_profit=None,
                        reduce_only=True,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                        authoritative_price=True,
                    )
                    rem_qty = max(0.0, round(rem_qty - trim_qty, 8))
                    held["qty"] = rem_qty
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    if isinstance(res, dict) and res.get("realized_pnl") is not None:
                        deployment.realized_pnl = round(
                            float(deployment.realized_pnl or 0.0) + float(res["realized_pnl"]), 4,
                        )
                    actions.append({"symbol": sym, "action": "ladder_tp", **fill, "qty": trim_qty, "executed": True, "order": res})
                    if rem_qty <= 1e-8:
                        open_positions.pop(sym, None)
                        pos_states.pop(sym, None)
                        cooldowns[sym] = current_4h_bar_ts
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "ladder_tp", "executed": False, "error": str(exc)[:180]})

            # Raise Paper DB stop_loss to breakeven as soon as 1st ladder rung (3x) locks profit
            if (
                not dry_evaluate
                and not was_be_locked
                and bool(step["updated_state"].get("be_lock"))
                and sym in open_positions
                and runner._is_paper_mode(deployment)
            ):
                from app.domain.paper_signal import PaperSignalPosition

                prefix = f"deployment:{deployment.id}"
                q_be = db.query(PaperSignalPosition).filter(
                    PaperSignalPosition.symbol == sym,
                    PaperSignalPosition.status == "open",
                    (PaperSignalPosition.source_type == prefix)
                    | (PaperSignalPosition.source_type.like(f"{prefix}:%")),
                )
                if deployment.tenant_id is not None:
                    q_be = q_be.filter(PaperSignalPosition.tenant_id == deployment.tenant_id)
                else:
                    q_be = q_be.filter(PaperSignalPosition.tenant_id.is_(None))
                for pos_row in q_be.all():
                    be_px = round_price(float(pos_row.entry_price or st["entry_price"]))
                    if pos_row.stop_loss is None or float(pos_row.stop_loss) < be_px:
                        pos_row.stop_loss = be_px
                db.flush()

            # Execute full 4h-close exit if triggered and still open
            if step["full_exit"] and sym in open_positions and float(open_positions[sym]["qty"]) > 0:
                close_qty = float(open_positions[sym]["qty"])
                ex_px = float(step["exit_price"] or live_px)
                last_sig_label = f"exit:{sym}:{step['exit_reason']}"
                if dry_evaluate:
                    actions.append({"symbol": sym, "action": "exit", "reason": step["exit_reason"], "price": ex_px, "qty": close_qty, "executed": False})
                    continue
                try:
                    res = await runner._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side="sell",
                        qty=close_qty,
                        price=ex_px,
                        stop_loss=None,
                        take_profit=None,
                        reduce_only=True,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                        authoritative_price=True,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    if isinstance(res, dict) and res.get("realized_pnl") is not None:
                        deployment.realized_pnl = round(
                            float(deployment.realized_pnl or 0.0) + float(res["realized_pnl"]), 4,
                        )
                    open_positions.pop(sym, None)
                    pos_states.pop(sym, None)
                    cooldowns[sym] = current_4h_bar_ts
                    actions.append({"symbol": sym, "action": "exit", "reason": step["exit_reason"], "price": ex_px, "qty": close_qty, "executed": True, "order": res})
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "exit", "reason": step["exit_reason"], "executed": False, "error": str(exc)[:180]})

        # 4. Stage 1 -> Stage 2 -> Stage 3 Entry Scan (only once per new closed 4h bar, or on dry_evaluate!)
        market_gate_ok = (alt_breadth <= max_breadth) and (btc_r7d >= min_btc_r7d) and (btc_r24 >= min_btc_r24)
        should_scan_entries = dry_evaluate or (current_4h_bar_ts != last_scan_bar_ts)
        pre_screened_count = 0
        passed_kline_count = 0
        blocked_retail_traps: list[str] = []

        if should_scan_entries and market_gate_ok and len(open_positions) < max_positions:
            # Stage 1 pre-screen across ALL 505+ Binance USDT perps:
            # Any coin capable of having 4h QV >= $2M and r4h >= +5% will pass qv_24h >= $2M & chg_24h >= +2%.
            pre_cands: list[tuple[float, str]] = []
            for bsym, tk in ticker_map.items():
                slash = _to_slash_symbol(bsym)
                if slash in open_positions:
                    continue
                if cooldowns.get(slash) == current_4h_bar_ts:
                    continue
                fr_val = fr_map.get(bsym, 0.0)
                if fr_val > 0.0005:
                    continue
                if tk["qv_24h"] < 2_000_000.0 or tk["chg_24h_pct"] < 2.0:
                    continue
                # Prioritize Perp-Only & strongest 24h momentum so cap=45 never misses true awakenings
                pre_score = (1000.0 if bsym not in spot_set else 0.0) + tk["chg_24h_pct"]
                pre_cands.append((pre_score, bsym))

            pre_cands.sort(reverse=True)
            scan_list = [bsym for _, bsym in pre_cands[:45]]
            pre_screened_count = len(scan_list)

            async def _eval_cand(bsym: str) -> dict[str, Any] | None:
                async with sem:
                    df_c = await asyncio.to_thread(_fetch_binance_4h_df_sync, bsym, 140)
                    if df_c is None or len(df_c) < 125:
                        return None
                    ev = evaluate_apex_4h_entry(
                        df_c,
                        funding_rate=fr_map.get(bsym, 0.0),
                        pre_qv_max_m=float(apex_cfg.get("pre_qv_max_m") or 8.0),
                        min_qv_4h=float(apex_cfg.get("min_qv_4h") or 2_000_000.0),
                        min_surge=float(apex_cfg.get("min_surge") or 10.0),
                        min_vol_mult=float(apex_cfg.get("min_vol_mult") or 5.0),
                        min_cpos=float(apex_cfg.get("min_cpos") or 0.65),
                        min_r4h=float(apex_cfg.get("min_r4h") or 0.05),
                        max_fr=float(apex_cfg.get("max_fr") or 0.0005),
                        require_cvd_pos=bool(apex_cfg.get("require_cvd_pos", True)),
                        eval_idx=-2,
                    )
                    if not ev.get("signal"):
                        return None
                    ev["bsym"] = bsym
                    ev["symbol"] = _to_slash_symbol(bsym)
                    ev["is_perp_only"] = bsym not in spot_set
                    ev["exec_price"] = float(df_c["close"].iloc[-1])
                    return ev

            eval_results = await asyncio.gather(*(_eval_cand(b) for b in scan_list))
            passed = [r for r in eval_results if r is not None]
            passed_kline_count = len(passed)

            # Stage 3: Live free Binance microstructure shield ONLY on passing breakout candidates!
            ranked_entries: list[tuple[float, dict[str, Any]]] = []
            for cand in passed:
                micro = await asyncio.to_thread(_fetch_binance_microstructure_sync, cand["bsym"])
                allowed, rej_reason, prio = score_apex_candidate(
                    is_perp_only=bool(cand["is_perp_only"]),
                    surge=float(cand["surge"]),
                    oi_24h_pct=micro.get("oi_24h_pct"),
                    top_ls=micro.get("top_ls"),
                    ret_ls=micro.get("ret_ls"),
                    max_retail_ls=max_retail_ls,
                )
                cand["micro"] = micro
                if not allowed:
                    blocked_retail_traps.append(f"{cand['symbol']}:{rej_reason}")
                    actions.append({
                        "symbol": cand["symbol"],
                        "action": "entry_blocked_microstructure",
                        "reason": rej_reason,
                        "executed": False,
                    })
                    continue
                ranked_entries.append((prio, cand))

            ranked_entries.sort(key=lambda x: x[0], reverse=True)

            # Budget & free-margin calculation
            capital_budget = max(100.0, float(deployment.capital_budget or 1000.0))
            realized_eq = max(100.0, capital_budget + float(deployment.realized_pnl or 0.0))
            used_margin = sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())

            for prio, cand in ranked_entries:
                if len(open_positions) >= max_positions:
                    break
                sym = cand["symbol"]
                exec_px = float(cand["exec_price"])
                if exec_px <= 0:
                    continue
                slot_w = perp_weight if cand["is_perp_only"] else spot_weight
                free_margin = max(0.0, realized_eq - used_margin)
                alloc_margin = min(free_margin, (realized_eq / max_positions) * slot_w)
                if alloc_margin < 15.0:
                    continue
                notional_usd = round(alloc_margin * eff_leverage, 2)
                qty = round(notional_usd / exec_px, 8)
                if qty <= 0:
                    continue

                sl_px = round_price(exec_px * (1.0 - sl_pct))
                # Set hard TP ceiling at 55x so intrabar MTM never prematurely caps a 10x-50x monster
                tp_px = round_price(exec_px * 55.0)
                last_sig_label = f"entry_long:{sym}"

                if dry_evaluate:
                    actions.append({
                        "symbol": sym,
                        "action": "entry",
                        "side": "long",
                        "price": exec_px,
                        "qty": qty,
                        "stop_loss": sl_px,
                        "take_profit": tp_px,
                        "is_perp_only": cand["is_perp_only"],
                        "surge": cand["surge"],
                        "cvd_24h": cand["cvd_24h"],
                        "micro": cand["micro"],
                        "priority": prio,
                        "executed": False,
                    })
                    continue

                try:
                    res = await runner._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side="buy",
                        qty=qty,
                        price=exec_px,
                        stop_loss=sl_px,
                        take_profit=tp_px,
                        reduce_only=False,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                        authoritative_price=True,
                    )
                    fill_px = float((res or {}).get("fill_price") or exec_px)
                    actual_notional = float((res or {}).get("notional_usd") or notional_usd)
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    used_margin += actual_notional / eff_leverage
                    open_positions[sym] = {
                        "qty": qty,
                        "entry_price": fill_px,
                        "side": "long",
                        "size_usdt": actual_notional,
                    }
                    pos_states[sym] = {
                        "entry_price": fill_px,
                        "init_qty": qty,
                        "init_size_usdt": actual_notional,
                        "peak_h": fill_px,
                        "peak_c": fill_px,
                        "min_fr": float(cand.get("funding_rate") or 0.0),
                        "lad_done": [False] * len(ladder),
                        "be_lock": False,
                        "bars_held": 0,
                        "last_bar_ts": current_4h_bar_ts,
                        "is_perp_only": bool(cand["is_perp_only"]),
                        "entry_micro": cand["micro"],
                    }
                    actions.append({
                        "symbol": sym,
                        "action": "entry",
                        "side": "long",
                        "price": fill_px,
                        "qty": qty,
                        "stop_loss": sl_px,
                        "is_perp_only": cand["is_perp_only"],
                        "surge": cand["surge"],
                        "cvd_24h": cand["cvd_24h"],
                        "micro": cand["micro"],
                        "executed": True,
                        "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "entry", "executed": False, "error": str(exc)[:180]})

            if not dry_evaluate:
                last_scan_bar_ts = current_4h_bar_ts

        # 5. Persist APEX telemetry & position state in sidecar_metadata
        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if not dry_evaluate:
            # Keep cooldown dict bounded
            if len(cooldowns) > 120:
                cooldowns = dict(list(cooldowns.items())[-120:])
            sidecar_meta["apex_state"] = {
                "last_scan_bar_ts": last_scan_bar_ts,
                "alt_breadth_7d": alt_breadth,
                "btc_r24": round(btc_r24, 4),
                "btc_r7d": round(btc_r7d, 4),
                "market_gate_ok": market_gate_ok,
                "universe_size": len(ticker_map),
                "pre_screened": pre_screened_count,
                "passed_kline": passed_kline_count,
                "blocked_retail_traps": blocked_retail_traps[:10],
                "positions": pos_states,
                "cooldowns": cooldowns,
            }
            sidecar_meta["open_positions"] = open_positions
            deployment.sidecar_metadata = sidecar_meta
            if not any(a.get("error") for a in actions):
                deployment.last_error = None
        db.flush()

        return {
            "deployment_id": deployment.id,
            "name": deployment.name,
            "engine_profile": "apex_512_monster_4h",
            "status": "evaluated",
            "market_gate_ok": market_gate_ok,
            "alt_breadth_7d": alt_breadth,
            "btc_r24": round(btc_r24, 4),
            "btc_r7d": round(btc_r7d, 4),
            "universe_size": len(ticker_map),
            "pre_screened": pre_screened_count,
            "passed_kline": passed_kline_count,
            "open_positions": len(open_positions),
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }

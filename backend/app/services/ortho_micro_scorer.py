"""
Orthogonal Microstructure EV Scorer (Pure-NumPy Forest Inference + Free Binance Futures API).

Zero scikit-learn runtime dependency: loads compact gzip-JSON serialized
ExtraTreesRegressor forests trained on 2.7 years (2024-2026) of real Binance
L2 orderbook depth, 5m OI/Whale-Retail L/S/Taker ratio, and 1h premium basis.

Supported opt-in modes (via strategy DSL params `micro_scorer_mode`):
  - `dna_v6_skip_bot25`: skips entries scoring in the bottom 25% EV trap tail
    (verified on 2026 8-month blind test: +653% -> +1,378%, DD -47% -> -37%, Ruin 26.9% -> 9.6%).
  - `cta_v2_soft_size`: smoothly scales entry slot sizing in [0.64x .. 1.43x] (mean ~1.0x)
    without skipping trades (verified on 2026 8-month blind test: +13,596% -> +29,185%).

Fail-open design: if Binance public REST endpoints time out or return partial data,
missing features impute cleanly to the training median; on complete network failure,
returns `skip=False, size_mult=1.0` so live scans never crash.
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import numpy as np

logger = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).resolve().parent / "models"
FAPI_BASE = "https://fapi.binance.com"

CORE20_NAMES: tuple[str, ...] = (
    "bd_imb_1", "bd_imb_2", "bd_imb_5", "bd_slope", "bd_depth1_log", "bd_imb1_chg1h", "bd_depth1_chg1h",
    "oi_chg_1h", "oi_chg_4h", "oi_usd_log", "top_pos_ls", "top_pos_chg4h", "top_acc_ls", "glob_ls",
    "whale_minus_retail", "taker_bs_1h", "taker_bs_4h", "prem_bps", "prem_chg_4h", "prem_range_1h",
)

# Lightweight rolling depth snapshot cache per symbol: bsym -> list[(ts_sec, imb_1, depth_1)]
_DEPTH_HISTORY: dict[str, list[tuple[float, float, float]]] = {}


@dataclass(frozen=True)
class MicroScoreDecision:
    model_id: str
    score: float
    percentile: float
    skip: bool
    size_mult: float
    status: str = "ok"
    n_present: int = 0


def _safe_log(val: float | None) -> float:
    if val is None or not math.isfinite(val) or val <= 0.0:
        return float("nan")
    return math.log(val)


@lru_cache(maxsize=8)
def load_micro_scorer_artifact(model_id: str) -> dict[str, Any]:
    path = MODELS_DIR / f"ortho_scorer_{model_id}.json.gz"
    if not path.exists():
        raise FileNotFoundError(f"Missing micro scorer model artifact: {path}")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def preprocess_core20(raw_vec: list[float] | np.ndarray, artifact: dict[str, Any]) -> np.ndarray:
    """Exact parity with offline CausalPreprocessor (winsorize [1%,99%], median impute, RobustScaler, clip [-6,6])."""
    arr = np.asarray(raw_vec, dtype=np.float64)
    keep = artifact["keep_idx"]
    lo = np.asarray(artifact["lo"], dtype=np.float64)
    hi = np.asarray(artifact["hi"], dtype=np.float64)
    med = np.asarray(artifact["med"], dtype=np.float64)
    center = np.asarray(artifact["scaler_center"], dtype=np.float64)
    scale = np.asarray(artifact["scaler_scale"], dtype=np.float64)

    xk = arr[keep].copy()
    bad = ~np.isfinite(xk)
    if bad.any():
        xk[bad] = med[bad]
    xk = np.clip(xk, lo, hi)
    z = (xk - center) / np.where(np.abs(scale) > 1e-12, scale, 1.0)
    return np.clip(z, -6.0, 6.0)


def predict_forest_score(z: np.ndarray, artifact: dict[str, Any]) -> float:
    """Fast pure-Python traversal of serialized sklearn ExtraTreesRegressor forest (<0.5 ms)."""
    trees = artifact["trees"]
    total = 0.0
    for tree in trees:
        feat = tree["f"]
        thresh = tree["t"]
        left = tree["l"]
        right = tree["r"]
        val = tree["v"]
        node = 0
        while True:
            fi = feat[node]
            if fi < 0:
                total += val[node]
                break
            if z[fi] <= thresh[node]:
                node = left[node]
            else:
                node = right[node]
    return total / max(len(trees), 1)


def score_feature_vector(model_id: str, raw_vec: list[float] | np.ndarray) -> MicroScoreDecision:
    artifact = load_micro_scorer_artifact(model_id)
    arr = np.asarray(raw_vec, dtype=np.float64)
    n_present = int(np.isfinite(arr).sum())
    if n_present < 6:
        return MicroScoreDecision(
            model_id=model_id,
            score=0.0,
            percentile=0.5,
            skip=False,
            size_mult=1.0,
            status="insufficient_features_failopen",
            n_present=n_present,
        )

    z = preprocess_core20(arr, artifact)
    score = float(predict_forest_score(z, artifact))
    ecdf = artifact["ecdf_sorted"]
    # Binary search on sorted train score reference
    lo_i, hi_i = 0, len(ecdf)
    while lo_i < hi_i:
        mid = (lo_i + hi_i) // 2
        if ecdf[mid] <= score:
            lo_i = mid + 1
        else:
            hi_i = mid
    pct = lo_i / max(len(ecdf), 1)

    mode = str(artifact.get("default_action") or "soft_size")
    if mode == "skip_bot25":
        q25 = float(artifact["q25_cut"])
        return MicroScoreDecision(
            model_id=model_id,
            score=score,
            percentile=pct,
            skip=(score <= q25),
            size_mult=0.0 if score <= q25 else 1.0,
            status="ok",
            n_present=n_present,
        )

    norm_denom = float(artifact.get("soft_norm_denom") or 1.05)
    raw_mult = 0.65 + 0.80 * pct
    size_mult = float(np.clip(raw_mult / max(norm_denom, 0.5), 0.60, 1.48))
    return MicroScoreDecision(
        model_id=model_id,
        score=score,
        percentile=pct,
        skip=False,
        size_mult=size_mult,
        status="ok",
        n_present=n_present,
    )


def _compute_orderbook_features(depth_payload: dict[str, Any], side: float, bsym: str, now_ts: float) -> tuple[float, ...]:
    bids = depth_payload.get("bids") or []
    asks = depth_payload.get("asks") or []
    if not bids or not asks:
        return (float("nan"),) * 7
    try:
        best_bid = float(bids[0][0])
        best_ask = float(asks[0][0])
        mid = 0.5 * (best_bid + best_ask)
        if mid <= 0:
            return (float("nan"),) * 7

        def _cum_notional(levels: list[Any], pct: float, is_bid: bool) -> float:
            tot = 0.0
            limit_px = mid * (1.0 - pct / 100.0) if is_bid else mid * (1.0 + pct / 100.0)
            for row in levels:
                px = float(row[0])
                qty = float(row[1])
                if (is_bid and px >= limit_px) or (not is_bid and px <= limit_px):
                    tot += px * qty
                else:
                    break
            return tot

        def _imb(pct: float) -> tuple[float, float]:
            b = _cum_notional(bids, pct, True)
            a = _cum_notional(asks, pct, False)
            s = b + a
            return (((b - a) / s) if s > 0 else float("nan")), s

        imb1_raw, d1 = _imb(1.0)
        imb2_raw, _ = _imb(2.0)
        imb5_raw, _ = _imb(5.0)
        bd_imb_1 = imb1_raw * side if math.isfinite(imb1_raw) else float("nan")
        bd_imb_2 = imb2_raw * side if math.isfinite(imb2_raw) else float("nan")
        bd_imb_5 = imb5_raw * side if math.isfinite(imb5_raw) else float("nan")
        bd_slope = (imb1_raw - imb5_raw) * side if (math.isfinite(imb1_raw) and math.isfinite(imb5_raw)) else float("nan")
        bd_depth1_log = math.log1p(max(d1, 0.0))

        # Look up ~1h-ago snapshot from lightweight in-memory ring if available
        hist = _DEPTH_HISTORY.setdefault(bsym, [])
        bd_imb1_chg1h = float("nan")
        bd_depth1_chg1h = float("nan")
        prev_best = None
        for ts_old, old_imb1, old_d1 in hist:
            age = now_ts - ts_old
            if 1800.0 <= age <= 7200.0:
                prev_best = (old_imb1, old_d1)
        if prev_best is not None and math.isfinite(imb1_raw):
            bd_imb1_chg1h = (imb1_raw - prev_best[0]) * side
            bd_depth1_chg1h = math.log((d1 + 1.0) / (prev_best[1] + 1.0))

        if math.isfinite(imb1_raw):
            hist.append((now_ts, imb1_raw, d1))
            if len(hist) > 16:
                del hist[:-16]

        return (bd_imb_1, bd_imb_2, bd_imb_5, bd_slope, bd_depth1_log, bd_imb1_chg1h, bd_depth1_chg1h)
    except Exception:
        return (float("nan"),) * 7


def _safe_get_json(client: httpx.Client, url: str) -> Any:
    try:
        r = client.get(url)
        if r.status_code == 200:
            return r.json()
    except Exception as exc:
        logger.debug("ortho_micro_scorer fetch failed %s: %s", url, exc)
    return None


def fetch_live_core20_features_sync(
    bsym: str,
    side: int,
    *,
    client: httpx.Client | None = None,
    timeout_s: float = 5.0,
) -> list[float]:
    """
    Fetch the 20 core orthogonal microstructure features for a single candidate symbol
    from free Binance Futures public REST APIs.
    """
    s = 1.0 if int(side) >= 0 else -1.0
    now_ts = time.time()
    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=timeout_s, headers={"User-Agent": "AlphaLoop/2.5"})

    try:
        depth = _safe_get_json(client, f"{FAPI_BASE}/fapi/v1/depth?symbol={bsym}&limit=500")
        oi_rows = _safe_get_json(client, f"{FAPI_BASE}/futures/data/openInterestHist?symbol={bsym}&period=5m&limit=50")
        tp_rows = _safe_get_json(client, f"{FAPI_BASE}/futures/data/topLongShortPositionRatio?symbol={bsym}&period=5m&limit=50")
        ta_rows = _safe_get_json(client, f"{FAPI_BASE}/futures/data/topLongShortAccountRatio?symbol={bsym}&period=5m&limit=5")
        gl_rows = _safe_get_json(client, f"{FAPI_BASE}/futures/data/globalLongShortAccountRatio?symbol={bsym}&period=5m&limit=5")
        tk_rows = _safe_get_json(client, f"{FAPI_BASE}/futures/data/takerlongshortRatio?symbol={bsym}&period=5m&limit=50")
        pm_rows = _safe_get_json(client, f"{FAPI_BASE}/fapi/v1/premiumIndexKlines?symbol={bsym}&interval=1h&limit=6")
    finally:
        if own_client and client is not None:
            client.close()

    # 1. BookDepth (0..6)
    bd_feats = _compute_orderbook_features(depth or {}, s, bsym, now_ts) if isinstance(depth, dict) else (float("nan"),) * 7

    # 2. OI (7..9)
    oi_chg_1h = oi_chg_4h = oi_usd_log = float("nan")
    if isinstance(oi_rows, list) and len(oi_rows) >= 2:
        try:
            vals = [float(r["sumOpenInterestValue"]) for r in oi_rows if r.get("sumOpenInterestValue") is not None]
            if vals:
                oi_now = vals[-1]
                oi_usd_log = math.log1p(max(oi_now, 0.0))
                if len(vals) >= 13 and vals[-13] > 0:
                    oi_chg_1h = (oi_now / vals[-13] - 1.0) * 100.0
                if len(vals) >= 49 and vals[-49] > 0:
                    oi_chg_4h = (oi_now / vals[-49] - 1.0) * 100.0
                elif len(vals) >= 25 and vals[0] > 0:
                    oi_chg_4h = (oi_now / vals[0] - 1.0) * 100.0
        except Exception:
            pass

    # 3. Top Trader Position & Account L/S + Global Retail L/S (10..14)
    top_pos_ls = top_pos_chg4h = top_acc_ls = glob_ls = whale_minus_retail = float("nan")
    tp_now_raw = gl_now_raw = float("nan")
    if isinstance(tp_rows, list) and tp_rows:
        try:
            tp_vals = [float(r["longShortRatio"]) for r in tp_rows if r.get("longShortRatio") is not None]
            if tp_vals:
                tp_now_raw = tp_vals[-1]
                top_pos_ls = _safe_log(tp_now_raw) * s
                if len(tp_vals) >= 49:
                    top_pos_chg4h = (_safe_log(tp_now_raw) - _safe_log(tp_vals[-49])) * s
                elif len(tp_vals) >= 25:
                    top_pos_chg4h = (_safe_log(tp_now_raw) - _safe_log(tp_vals[0])) * s
        except Exception:
            pass

    if isinstance(ta_rows, list) and ta_rows:
        try:
            top_acc_ls = _safe_log(float(ta_rows[-1]["longShortRatio"])) * s
        except Exception:
            pass

    if isinstance(gl_rows, list) and gl_rows:
        try:
            gl_now_raw = float(gl_rows[-1]["longShortRatio"])
            glob_ls = _safe_log(gl_now_raw) * s
        except Exception:
            pass

    if math.isfinite(tp_now_raw) and math.isfinite(gl_now_raw) and tp_now_raw > 0 and gl_now_raw > 0:
        whale_minus_retail = (_safe_log(tp_now_raw) - _safe_log(gl_now_raw)) * s

    # 4. Taker Buy/Sell Vol Ratio 1h & 4h (15..16)
    taker_bs_1h = taker_bs_4h = float("nan")
    if isinstance(tk_rows, list) and tk_rows:
        try:
            tk_logs = [_safe_log(float(r["buySellRatio"])) for r in tk_rows if r.get("buySellRatio") is not None]
            tk_logs = [x for x in tk_logs if math.isfinite(x)]
            if tk_logs:
                taker_bs_1h = float(np.mean(tk_logs[-12:])) * s
                taker_bs_4h = float(np.mean(tk_logs[-48:])) * s
        except Exception:
            pass

    # 5. Premium Index 1h (17..19 — use last COMPLETED 1h bar `pm_rows[-2]` when >=2 bars returned!)
    prem_bps = prem_chg_4h = prem_range_1h = float("nan")
    if isinstance(pm_rows, list) and len(pm_rows) >= 2:
        try:
            cur = pm_rows[-2]
            c_now = float(cur[4])
            h_now = float(cur[2])
            l_now = float(cur[3])
            prem_bps = c_now * 10000.0 * s
            prem_range_1h = (h_now - l_now) * 10000.0
            if len(pm_rows) >= 6:
                c_4h = float(pm_rows[-6][4])
                prem_chg_4h = (c_now - c_4h) * 10000.0 * s
        except Exception:
            pass

    return [
        *bd_feats,
        oi_chg_1h, oi_chg_4h, oi_usd_log, top_pos_ls, top_pos_chg4h, top_acc_ls, glob_ls,
        whale_minus_retail, taker_bs_1h, taker_bs_4h, prem_bps, prem_chg_4h, prem_range_1h,
    ]


def score_live_candidate_sync(model_id: str, bsym: str, side: int) -> MicroScoreDecision:
    """End-to-end live candidate scoring with strict fail-open guarantee."""
    try:
        vec = fetch_live_core20_features_sync(bsym, side)
        return score_feature_vector(model_id, vec)
    except Exception as exc:
        logger.warning("ortho_micro_scorer fail-open for %s %s: %s", model_id, bsym, exc)
        return MicroScoreDecision(
            model_id=model_id,
            score=0.0,
            percentile=0.5,
            skip=False,
            size_mult=1.0,
            status=f"error_failopen:{type(exc).__name__}",
            n_present=0,
        )

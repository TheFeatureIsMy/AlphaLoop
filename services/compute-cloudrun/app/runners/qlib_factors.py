"""Self-contained Qlib Alpha158 + LightGBM cross-sectional ranker for Cloud Run."""
from __future__ import annotations

import gc
import math
import time
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

MIN_UNIVERSE = 4
MIN_BARS = 40
TRADING_DAYS_PER_YEAR = 365

ALPHA158_FEATURE_DESC: dict[str, str] = {
    "alpha158_kmid": "K线实体涨幅 (Close-Open)/Open",
    "alpha158_klen": "K线振幅 (High-Low)/Open",
    "alpha158_ksft": "收盘重心偏移 (2C-H-L)/Open",
    "alpha158_roc20": "20日价格动量 ROC20",
    "alpha158_rsv20": "20日通道分位 RSV20",
    "alpha158_ma_ratio20": "20日均线偏离 MA20/C-1",
    "alpha158_std20": "20日标准化波动 STD20",
    "alpha158_corr_pv20": "20日量价相关性 CORR20",
    "alpha158_vstd20": "20日成交量波动 VSTD20",
    "alpha158_imxd20": "20日高低点时序差 IMXD20",
    "momentum_5": "5日短期动量",
    "rsi_14": "14日相对强弱 RSI",
    "vol_ratio_5_20": "短长期波动率比",
}


def lightgbm_available() -> bool:
    try:
        import lightgbm  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def bars_to_ohlcv_df(bars: list[dict[str, Any]]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    df = pd.DataFrame(bars)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df.get(col, 0.0), errors="coerce")
    ts = pd.to_numeric(df["timestamp"], errors="coerce")
    if ts.notna().any():
        unit = "ms" if float(ts.dropna().iloc[0]) > 1e11 else "s"
        df["date"] = pd.to_datetime(ts, unit=unit, utc=True).dt.normalize().dt.tz_localize(None)
    else:
        df["date"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True).dt.normalize().dt.tz_localize(None)
    return (
        df.dropna(subset=["date", "close"])
        .drop_duplicates(subset=["date"])
        .set_index("date")
        .sort_index()
    )


def _compute_alpha158_features(df: pd.DataFrame) -> pd.DataFrame:
    open_s = df["open"].astype(float)
    high_s = df["high"].astype(float)
    low_s = df["low"].astype(float)
    close_s = df["close"].astype(float)
    vol_s = df["volume"].astype(float)

    eps = 1e-12
    safe_open = open_s.replace(0, np.nan)
    safe_close = close_s.replace(0, np.nan)

    roll_low = low_s.rolling(20).min()
    roll_high = high_s.rolling(20).max()
    rsv20 = (close_s - roll_low) / (roll_high - roll_low).replace(0, np.nan)

    ma20 = close_s.rolling(20).mean()
    std20 = close_s.rolling(20).std() / safe_close
    corr_pv20 = close_s.pct_change().rolling(20).corr(vol_s.pct_change())
    vstd20 = vol_s.rolling(20).std() / (vol_s.rolling(20).mean().replace(0, np.nan) + eps)

    def _imxd(arr: np.ndarray) -> float:
        if len(arr) < 2:
            return 0.0
        return float(np.argmax(arr) - np.argmin(arr)) / len(arr)

    imxd20 = close_s.rolling(20).apply(_imxd, raw=True)

    delta = close_s.diff()
    gain = delta.where(delta > 0, 0.0).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi14 = (100.0 - (100.0 / (1.0 + rs))) / 50.0 - 1.0

    log_rets = np.log(close_s / close_s.shift(1).replace(0, np.nan))
    vol5 = log_rets.rolling(5).std() * math.sqrt(TRADING_DAYS_PER_YEAR)
    vol20 = log_rets.rolling(20).std() * math.sqrt(TRADING_DAYS_PER_YEAR)

    feats = pd.DataFrame(
        {
            "alpha158_kmid": (close_s - open_s) / safe_open,
            "alpha158_klen": (high_s - low_s) / safe_open,
            "alpha158_ksft": (2.0 * close_s - high_s - low_s) / safe_open,
            "alpha158_roc20": close_s.pct_change(20),
            "alpha158_rsv20": rsv20,
            "alpha158_ma_ratio20": ma20 / safe_close - 1.0,
            "alpha158_std20": std20,
            "alpha158_corr_pv20": corr_pv20,
            "alpha158_vstd20": vstd20,
            "alpha158_imxd20": imxd20,
            "momentum_5": close_s.pct_change(5),
            "rsi_14": rsi14,
            "vol_ratio_5_20": vol5 / vol20.replace(0, np.nan),
        },
        index=df.index,
    )
    return feats.replace([np.inf, -np.inf], np.nan)


def _cs_zscore_panel(panel: pd.DataFrame, feature_cols: list[str]) -> pd.DataFrame:
    out = panel.copy()
    for col in feature_cols:
        grp = out.groupby("date")[col]
        mean = grp.transform("mean")
        std = grp.transform("std").replace(0, np.nan)
        out[col] = ((out[col] - mean) / std).clip(-3.0, 3.0).fillna(0.0)
    return out


def _hac_std(values: np.ndarray, max_lag: int) -> float:
    """Standard deviation adjusted for autocorrelation (Newey-West).

    Forward returns over `forward_days` bars overlap, so consecutive IC observations are
    dependent and the plain sample std understates dispersion, inflating IR.
    """
    n = len(values)
    if n < 3:
        return float(np.std(values, ddof=1)) if n > 1 else 0.0
    d = values - values.mean()
    var = float(d @ d) / (n - 1)
    lags = min(max(0, int(max_lag)), n - 2)
    for lag in range(1, lags + 1):
        weight = 1.0 - lag / (lags + 1.0)
        var += 2.0 * weight * float(d[lag:] @ d[:-lag]) / (n - 1)
    return math.sqrt(var) if var > 0.0 else 0.0


def _fit_predict_model(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_test: np.ndarray,
    X_latest: np.ndarray,
    feature_names: list[str],
) -> tuple[np.ndarray, np.ndarray, dict[str, float], str]:
    try:
        import lightgbm as lgb  # type: ignore

        model = lgb.LGBMRegressor(
            n_estimators=120,
            learning_rate=0.05,
            num_leaves=15,
            subsample=0.8,
            colsample_bytree=0.8,
            min_child_samples=max(5, min(20, len(X_train) // 20)),
            random_state=42,
            verbose=-1,
            n_jobs=2,
        )
        model.fit(X_train, y_train)
        test_pred = np.asarray(model.predict(X_test), dtype=float)
        latest_pred = np.asarray(model.predict(X_latest), dtype=float)
        raw_imp = np.asarray(model.feature_importances_, dtype=float)
        total = float(raw_imp.sum()) or 1.0
        importances = {
            name: round(float(val) / total * 100.0, 2)
            for name, val in zip(feature_names, raw_imp)
        }
        return test_pred, latest_pred, importances, "qlib_alpha158_lightgbm"
    except Exception:
        lam = 5.0
        X_tr_aug = np.column_stack([X_train, np.ones(len(X_train))])
        X_te_aug = np.column_stack([X_test, np.ones(len(X_test))])
        X_la_aug = np.column_stack([X_latest, np.ones(len(X_latest))])
        reg = lam * np.eye(X_tr_aug.shape[1])
        reg[-1, -1] = 0.0
        weights = np.linalg.solve(X_tr_aug.T @ X_tr_aug + reg, X_tr_aug.T @ y_train)
        test_pred = X_te_aug @ weights
        latest_pred = X_la_aug @ weights
        abs_w = np.abs(weights[:-1])
        total = float(abs_w.sum()) or 1.0
        importances = {
            name: round(float(val) / total * 100.0, 2)
            for name, val in zip(feature_names, abs_w)
        }
        return test_pred, latest_pred, importances, "qlib_alpha158_ridge"


def compute_qlib_rank(
    *,
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    market: str = "crypto",
    period: str = "6M",
    forward_days: int = 5,
    train_ratio: float = 0.7,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ohlcv_map: dict[str, pd.DataFrame] = {}
    for sym, bars in candles_by_symbol.items():
        df = bars_to_ohlcv_df(bars)
        if len(df) >= MIN_BARS:
            ohlcv_map[sym] = df

    if len(ohlcv_map) < MIN_UNIVERSE:
        return {
            "status": "insufficient_data",
            "engine": "qlib_alpha158_lightgbm",
            "market": market,
            "message": f"仅收到 {len(ohlcv_map)} 只有效标的行情（至少需要 {MIN_UNIVERSE} 只）",
            "compute_backend": "cloud_run",
        }

    feature_cols = list(ALPHA158_FEATURE_DESC.keys())
    rows: list[pd.DataFrame] = []
    latest_rows: list[pd.DataFrame] = []
    latest_meta: dict[str, dict[str, float]] = {}

    for sym, df in ohlcv_map.items():
        feats = _compute_alpha158_features(df)
        fwd_ret = df["close"].shift(-forward_days) / df["close"] - 1.0
        feats["symbol"] = sym
        feats["date"] = feats.index
        feats["fwd_ret"] = fwd_ret.values

        valid_latest = feats.dropna(subset=["alpha158_roc20"])
        if not valid_latest.empty:
            last = valid_latest.iloc[[-1]].copy()
            latest_rows.append(last)
            latest_meta[sym] = {
                "last_close": float(df["close"].iloc[-1]),
                "ret_20d_pct": round(float(last["alpha158_roc20"].iloc[0]) * 100.0, 2),
                "rsv20": round(float(last["alpha158_rsv20"].iloc[0]) if pd.notna(last["alpha158_rsv20"].iloc[0]) else 0.5, 3),
                "corr_pv20": round(float(last["alpha158_corr_pv20"].iloc[0]) if pd.notna(last["alpha158_corr_pv20"].iloc[0]) else 0.0, 3),
            }

        labeled = feats.dropna(subset=["fwd_ret", "alpha158_roc20"])
        if not labeled.empty:
            rows.append(labeled)

    if not rows or not latest_rows:
        return {
            "status": "insufficient_data",
            "engine": "qlib_alpha158_lightgbm",
            "market": market,
            "message": "有效特征样本不足，无法构建 Alpha158 截面面板",
            "compute_backend": "cloud_run",
        }

    panel = pd.concat(rows, ignore_index=True)
    panel_norm = _cs_zscore_panel(panel, feature_cols)
    dates = sorted(panel_norm["date"].unique())
    if len(dates) < 20:
        return {
            "status": "insufficient_data",
            "engine": "qlib_alpha158_lightgbm",
            "market": market,
            "message": f"对齐交易日仅 {len(dates)} 天（至少需要 20 天）",
            "compute_backend": "cloud_run",
        }

    split_idx = max(10, min(len(dates) - 5, int(len(dates) * train_ratio)))
    train_dates = set(dates[:split_idx])
    test_dates = set(dates[split_idx:])

    train_df = panel_norm[panel_norm["date"].isin(train_dates)]
    test_df = panel_norm[panel_norm["date"].isin(test_dates)].copy()
    latest_df = pd.concat(latest_rows, ignore_index=True)
    latest_norm = latest_df.copy()
    for col in feature_cols:
        mean = float(latest_norm[col].mean()) if latest_norm[col].notna().any() else 0.0
        std = float(latest_norm[col].std()) if latest_norm[col].notna().sum() > 1 else 0.0
        if std > 1e-9:
            latest_norm[col] = ((latest_norm[col] - mean) / std).clip(-3.0, 3.0).fillna(0.0)
        else:
            latest_norm[col] = 0.0

    X_train = train_df[feature_cols].to_numpy(dtype=float)
    y_train = train_df["fwd_ret"].clip(-0.5, 0.5).to_numpy(dtype=float)
    X_test = test_df[feature_cols].to_numpy(dtype=float)
    X_latest = latest_norm[feature_cols].to_numpy(dtype=float)

    test_pred, latest_pred, importances, engine_name = _fit_predict_model(
        X_train, y_train, X_test, X_latest, feature_cols
    )
    test_df["pred"] = test_pred

    ic_list: list[float] = []
    rank_ic_list: list[float] = []
    ls_rets: list[float] = []
    for _, grp in test_df.groupby("date"):
        if len(grp) < 4:
            continue
        p = grp["pred"].to_numpy(dtype=float)
        y = grp["fwd_ret"].to_numpy(dtype=float)
        if np.std(p) > 1e-12 and np.std(y) > 1e-12:
            ic = float(np.corrcoef(p, y)[0, 1])
            ric = float(spearmanr(p, y).statistic)
            if not math.isnan(ic):
                ic_list.append(ic)
            if not math.isnan(ric):
                rank_ic_list.append(ric)
        k = max(1, len(grp) // 4)
        ordered = grp.sort_values("pred", ascending=False)
        top_r = float(ordered.head(k)["fwd_ret"].mean())
        bot_r = float(ordered.tail(k)["fwd_ret"].mean())
        ls_rets.append((top_r - bot_r) / max(1, forward_days))

    ic_s = pd.Series(ic_list, dtype=float)
    ric_s = pd.Series(rank_ic_list, dtype=float)
    ls_s = pd.Series(ls_rets, dtype=float)

    ic_mean = float(ic_s.mean()) if len(ic_s) else 0.0
    ic_std = float(ic_s.std()) if len(ic_s) > 1 else 0.0
    ic_std_hac = _hac_std(ic_s.to_numpy(dtype=float), forward_days - 1)
    ic_ir = ic_mean / ic_std_hac if ic_std_hac > 1e-9 else 0.0
    rank_ic_mean = float(ric_s.mean()) if len(ric_s) else 0.0
    ls_cum = float((1.0 + ls_s).prod() - 1.0) if len(ls_s) else 0.0
    ls_std = float(ls_s.std()) if len(ls_s) > 1 else 0.0
    ann_days = 365.0 if market == "crypto" else 252.0
    # Overlapping windows leave only every forward_days-th sample independent: annualise with ann_days / forward_days periods.
    ls_sharpe = (float(ls_s.mean()) / ls_std * math.sqrt(ann_days / max(1, forward_days))) if ls_std > 1e-9 else 0.0

    latest_norm["pred"] = latest_pred
    pred_mean = float(latest_norm["pred"].mean())
    pred_std = float(latest_norm["pred"].std()) or 1e-6
    latest_norm["z_score"] = (latest_norm["pred"] - pred_mean) / pred_std
    ranked_df = latest_norm.sort_values("pred", ascending=False).reset_index(drop=True)

    rankings: list[dict[str, Any]] = []
    n_total = len(ranked_df)
    for idx, row in ranked_df.iterrows():
        sym = str(row["symbol"])
        z = float(row["z_score"])
        pct = float(row["pred"]) * 100.0
        if idx < max(1, n_total // 4) and z > 0.2:
            signal = "OVERWEIGHT"
        elif idx >= n_total - max(1, n_total // 4) and z < -0.2:
            signal = "UNDERWEIGHT"
        else:
            signal = "NEUTRAL"
        meta = latest_meta.get(sym, {})
        last_close = meta.get("last_close", 0.0)
        rankings.append(
            {
                "rank": idx + 1,
                "symbol": sym,
                "predicted_return_pct": round(pct, 2),
                "z_score": round(z, 3),
                "signal": signal,
                "last_close": round(last_close, 6 if last_close < 1 else 2),
                "ret_20d_pct": meta.get("ret_20d_pct", 0.0),
                "rsv20": meta.get("rsv20", 0.5),
                "corr_pv20": meta.get("corr_pv20", 0.0),
            }
        )

    sorted_imp = sorted(importances.items(), key=lambda kv: kv[1], reverse=True)
    feature_importances = [
        {
            "feature": fname,
            "importance_pct": pct,
            "description": ALPHA158_FEATURE_DESC.get(fname, fname),
        }
        for fname, pct in sorted_imp[:8]
    ]

    del panel, panel_norm, train_df, test_df, latest_df, latest_norm
    gc.collect()

    return {
        "status": "ok",
        "engine": engine_name,
        "pyqlib_native_available": False,
        "compute_backend": "cloud_run",
        "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "market": market,
        "period": period,
        "forward_days": forward_days,
        "universe_size": len(ohlcv_map),
        "train_days": len(train_dates),
        "test_days": len(test_dates),
        "feature_count": len(feature_cols),
        "metrics": {
            "ic_mean": round(ic_mean, 4),
            "ic_std": round(ic_std, 4),
            "ic_std_hac": round(ic_std_hac, 4),
            "ic_ir": round(ic_ir, 4),
            "rank_ic_mean": round(rank_ic_mean, 4),
            "long_short_return": round(ls_cum, 4),
            "long_short_sharpe": round(ls_sharpe, 4),
            "ic_valid": ic_mean > 0.03,
            "rank_ic_valid": rank_ic_mean > 0.04,
        },
        "feature_importances": feature_importances,
        "rankings": rankings,
    }

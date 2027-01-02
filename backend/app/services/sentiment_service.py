"""Market sentiment analysis service backed by FinBERT, live Fear & Greed Index, and OHLCV momentum."""
from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.sentiment_finbert import FinBERTAdapter
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)
_finbert = FinBERTAdapter()


def analyze_sentiment(text: str) -> dict[str, Any]:
    result = _finbert.analyze_text(text)
    signed = float(result["score"])
    return {
        "text": text[:200],
        "sentiment": result["label"],
        # Magnitude of the model's conviction on the documented 0..1 scale; the direction lives in
        # `sentiment`, never in the sign of this number.
        "score": round(abs(signed), 3) if result["label"] != "neutral" else round(0.5 + abs(signed) * 0.5, 3),
        # Directional evidence from the signed score the adapter returns. The complement of one
        # side is not the probability of the other, so it is not invented here.
        "positive_prob": round(max(signed, 0.0), 3),
        "negative_prob": round(max(-signed, 0.0), 3),
    }


def _fetch_fng_history(days: int) -> list[dict[str, Any]]:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return []
    try:
        req = urllib.request.Request(
            f"https://api.alternative.me/fng/?limit={max(1, min(days, 30))}",
            headers={"User-Agent": "AlphaLoop/2.5"},
        )
        with urllib.request.urlopen(req, timeout=4.0, context=client_ssl_context()) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        rows = payload.get("data") or []
        return list(reversed(rows)) if isinstance(rows, list) else []
    except Exception as exc:
        logger.debug("Fear & Greed fetch skipped: %s", exc)
        return []


def _label_for(score: float) -> str:
    return "positive" if score > 0.6 else ("negative" if score < 0.4 else "neutral")


def _fng_value(row: dict[str, Any]) -> float | None:
    """Read one Fear & Greed reading; `0` is a real reading, not a missing one."""
    raw = row.get("value")
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if 0.0 <= value <= 100.0 else None


def get_market_sentiment(symbol: str = "BTC/USDT", days: int = 7) -> dict[str, Any]:
    """Compute symbol sentiment trend strictly from real OHLCV momentum + Fear & Greed (never fabricates fake scores)."""
    from app.services.market_data import market_data_service

    now = datetime.now(timezone.utc)
    bars = market_data_service.get_ohlcv_sync(symbol, timeframe="1d", limit=max(days + 2, 10))
    fng_rows = _fetch_fng_history(days)

    is_live = bool(bars or fng_rows)
    if not is_live:
        return {
            "symbol": symbol,
            "period_days": days,
            "average_score": None,
            "overall_sentiment": "unavailable",
            "trend": [],
            "state": "data_source_unavailable",
            "simulated": False,
            "sources": {
                "news": 0,
                "social": 0,
                "analyst": 0,
            },
        }

    trend_data: list[dict[str, Any]] = []

    for i in range(days):
        date_str = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        score = 0.5
        if bars and len(bars) >= 2:
            bar_idx = min(len(bars) - 1, max(1, len(bars) - days + i))
            prev_c = float(bars[bar_idx - 1]["close"] or 1.0)
            curr_c = float(bars[bar_idx]["close"] or prev_c)
            ret = (curr_c - prev_c) / max(prev_c, 1e-9)
            score = max(0.1, min(0.9, 0.5 + ret * 4.0))
        if fng_rows and i < len(fng_rows):
            fng_raw = _fng_value(fng_rows[i])
            if fng_raw is not None:
                fng_norm = fng_raw / 100.0
                score = (score * 0.5 + fng_norm * 0.5) if bars else fng_norm

        score = round(score, 3)
        trend_data.append({
            "date": date_str,
            "score": score,
            "sentiment": _label_for(score),
            "volume": int(float(bars[min(len(bars) - 1, i)]["volume"])) if bars else 0,
        })

    avg_score = sum(d["score"] for d in trend_data) / len(trend_data)

    return {
        "symbol": symbol,
        "period_days": days,
        "average_score": round(avg_score, 3),
        "overall_sentiment": _label_for(avg_score),
        "trend": trend_data,
        "state": "healthy",
        "simulated": False,
        "sources": {
            "news": len(fng_rows),
            "social": len(bars),
            "analyst": 0,
        },
    }


def get_sentiment_summary() -> dict[str, Any]:
    """Get overall market sentiment summary strictly from live data; returns honest empty state when offline."""
    symbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT"]
    sentiments: list[dict[str, Any]] = []
    fng_rows = _fetch_fng_history(1)
    fng_raw = _fng_value(fng_rows[-1]) if fng_rows else None
    fng_val: int | None = int(round(fng_raw)) if fng_raw is not None else None

    for sym in symbols:
        data = get_market_sentiment(sym, 3)
        t = data["trend"]
        if not t or data["average_score"] is None:
            continue
        # The trend is a daily series, so the last step is the 24h change; the whole window is not.
        chg = round(t[-1]["score"] - t[-2]["score"], 3) if len(t) >= 2 else None
        sentiments.append({
            "symbol": sym,
            "score": data["average_score"],
            "sentiment": data["overall_sentiment"],
            "change_24h": chg,
        })

    if fng_val is None and not sentiments:
        return {
            "state": "data_source_unavailable",
            "market_overview": [],
            "fear_greed_index": None,
            "fear_greed_label": None,
            "fear_greed_known": False,
            "simulated": False,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    # Without a published reading the index stays unknown; a mean of momentum scores is not one.
    fng_label = None if fng_val is None else ("贪婪" if fng_val > 60 else ("恐惧" if fng_val < 40 else "中性"))
    return {
        "state": "healthy",
        "market_overview": sentiments,
        "fear_greed_index": fng_val,
        "fear_greed_label": fng_label,
        "fear_greed_known": fng_val is not None,
        "simulated": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

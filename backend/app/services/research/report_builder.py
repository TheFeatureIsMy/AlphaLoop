"""Build ResearchReport from LLM output.

Handles JSON parsing and validation. Never fabricates degraded/mock verdicts.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

import aiohttp

from app.schemas.research_v2 import AgentOpinion, ResearchReportData
from app.services.llm_service import LLMResponse, LLMService
from app.services.providers.categories.cex.binance import LIVE_REST_BASE
from app.services.research.prompt_templates import (
    RESEARCH_SYSTEM_PROMPT,
    RESEARCH_USER_PROMPT,
)
from app.services.sector_catalog import get_sector_meta
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)


VALID_RATINGS = {"Buy", "Overweight", "Hold", "Underweight", "Sell"}
VALID_DIRECTIONS = {"long", "short", "hold", "risk"}
VALID_RISK_LEVELS = {"low", "medium", "high", "extreme"}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _extract_json_text(raw: str) -> str:
    """Strip <think> tags, markdown code fences, or surrounding prose around JSON."""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw or "", flags=re.IGNORECASE).strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    if not cleaned.startswith("{"):
        start_idx = cleaned.find("{")
        end_idx = cleaned.rfind("}")
        if start_idx != -1 and end_idx > start_idx:
            cleaned = cleaned[start_idx : end_idx + 1]
    return cleaned


def _decode_report_dict(raw: str) -> dict[str, Any]:
    """Robustly extract the CIO report JSON object even when reasoning models emit extra braces or prose."""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw or "", flags=re.IGNORECASE).strip()
    candidates: list[dict[str, Any]] = []
    # 1. Fast path on fence-stripped text
    extracted = _extract_json_text(cleaned)
    try:
        parsed = json.loads(extracted)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Scan every '{' with raw_decode to tolerate leading snippets or trailing notes
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        idx = cleaned.find("{", pos)
        if idx == -1:
            break
        try:
            obj, end = decoder.raw_decode(cleaned, idx)
            if isinstance(obj, dict):
                candidates.append(obj)
            pos = max(end, idx + 1)
        except json.JSONDecodeError:
            pos = idx + 1

    if not candidates:
        # 3. Last-resort salvage for JSON truncated mid-stream (e.g. reasoning model hit max_output_tokens):
        #    extract any completed top-level scalar/array fields rather than failing on a missing closing '}'.
        salvaged: dict[str, Any] = {}
        for key in ("rating", "direction", "risk_level", "summary", "model_interpretation", "trading_implication", "risk_warning", "strategy_impact"):
            m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned)
            if m:
                try:
                    salvaged[key] = json.loads(f'"{m.group(1)}"')
                except Exception:
                    salvaged[key] = m.group(1)
        for num_key in ("confidence", "uncertainty"):
            m = re.search(rf'"{num_key}"\s*:\s*([0-9]+(?:\.[0-9]+)?)', cleaned)
            if m:
                salvaged[num_key] = float(m.group(1))
        if salvaged.get("summary") and salvaged.get("rating"):
            return salvaged
        raise json.JSONDecodeError("No valid JSON object found in LLM output", cleaned, 0)

    # Prefer the object containing core report keys ('rating' / 'summary'), else the largest dict
    def _rank(d: dict[str, Any]) -> tuple[int, int]:
        score = sum(1 for k in ("rating", "summary", "direction", "agent_opinions", "facts") if k in d)
        return (score, len(d))

    candidates.sort(key=_rank, reverse=True)
    return candidates[0]


def _as_text(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return "\n".join(
            json.dumps(x, ensure_ascii=False) if isinstance(x, dict) else str(x)
            for x in val
            if x is not None and str(x).strip()
        )
    if isinstance(val, dict):
        return "；".join(f"{k}: {v}" for k, v in val.items() if v is not None)
    return str(val)


def _as_str_list(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, str):
        return [val] if val.strip() else []
    if isinstance(val, list):
        return [str(x) for x in val if x is not None and str(x).strip()]
    return [str(val)]


def _parse_report_json(raw: str, symbol: str, market: str, timeframe: str) -> ResearchReportData:
    data = _decode_report_dict(raw)

    rating = data.get("rating", "Hold")
    if rating not in VALID_RATINGS:
        rating = "Hold"

    direction = data.get("direction", "hold")
    if direction not in VALID_DIRECTIONS:
        direction = "hold"

    risk_level = data.get("risk_level", "medium")
    if risk_level not in VALID_RISK_LEVELS:
        risk_level = "medium"

    confidence = float(data.get("confidence", 0.0))
    confidence = max(0.0, min(1.0, confidence))

    opinions: dict[str, AgentOpinion] = {}
    raw_opinions = data.get("agent_opinions", {})
    if isinstance(raw_opinions, dict):
        for role, opinion_data in raw_opinions.items():
            if isinstance(opinion_data, dict):
                opinions[role] = AgentOpinion(
                    role=_as_text(opinion_data.get("role"), role),
                    stance=_as_text(opinion_data.get("stance"), "neutral"),
                    reasoning=_as_text(opinion_data.get("reasoning"), ""),
                    confidence=max(0.0, min(1.0, float(opinion_data.get("confidence", 0.5)))),
                    key_factors=_as_str_list(opinion_data.get("key_factors")),
                )

    # New fields for v2.5.1 prompt
    uncertainty = float(data.get("uncertainty", 0.5))
    uncertainty = max(0.0, min(1.0, uncertainty))

    facts = _as_str_list(data.get("facts"))
    model_interpretation = _as_text(data.get("model_interpretation"))
    trading_implication = _as_text(data.get("trading_implication"))
    risk_warning = _as_text(data.get("risk_warning"))
    strategy_impact = _as_text(data.get("strategy_impact"))

    # evidence can be list of strings or list of dicts
    raw_evidence = data.get("evidence", [])
    evidence_strings = []
    for ev in raw_evidence if isinstance(raw_evidence, list) else []:
        if isinstance(ev, str):
            evidence_strings.append(ev)
        elif isinstance(ev, dict):
            source = ev.get("source", "unknown")
            observation = ev.get("observation", "")
            evidence_strings.append(f"[{source}] {observation}")

    return ResearchReportData(
        symbol=symbol,
        market=market,
        timeframe=timeframe,
        rating=rating,
        direction=direction,
        confidence=confidence,
        uncertainty=uncertainty,
        risk_level=risk_level,
        agent_opinions=opinions,
        summary=_as_text(data.get("summary")),
        facts=facts,
        model_interpretation=model_interpretation,
        trading_implication=trading_implication,
        risk_warning=risk_warning,
        strategy_impact=strategy_impact,
        evidence=evidence_strings,
        created_at=datetime.now(timezone.utc),
    )


def _spot_symbol(symbol: str) -> str:
    return symbol.replace("/", "").replace("-", "").upper()


def _kline_interval(timeframe: str) -> str:
    allowed = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d"}
    return timeframe if timeframe in allowed else "1d"


def _is_a_share(symbol: str) -> bool:
    s = symbol.strip().upper()
    return s.endswith((".SH", ".SZ", ".BJ")) or bool(re.fullmatch(r"\d{6}", s))


def _is_hk_stock(symbol: str) -> bool:
    s = symbol.strip().upper()
    return s.endswith(".HK") or bool(re.fullmatch(r"\d{5}", s))


def _is_equity(symbol: str) -> bool:
    from app.services.equity_market_data import is_equity_symbol

    return is_equity_symbol(symbol)


def _gtimg_code(symbol: str) -> str:
    from app.services.equity_market_data import tencent_codes

    return tencent_codes(symbol)[-1]


async def _fetch_equity_gtimg_klines(symbol: str, limit: int = 120) -> list:
    """Fetch last ``limit`` OHLCV bars via unified equity market data client (default 120 for valid EMA60 & Hurst)."""
    from app.services.equity_market_data import fetch_equity_klines

    bars = await asyncio.to_thread(fetch_equity_klines, symbol, timeframe="1d", limit=limit)
    if len(bars) < 2:
        raise RuntimeError(f"equity klines unavailable for {symbol}")
    return [
        [
            datetime.fromtimestamp(b["time"], tz=timezone.utc).strftime("%Y-%m-%d"),
            b["open"],
            b["high"],
            b["low"],
            b["close"],
            b["volume"],
        ]
        for b in bars[-limit:]
    ]


_OKX_BAR_MAP = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1H",
    "2h": "2H",
    "4h": "4H",
    "6h": "6H",
    "12h": "12H",
    "1d": "1Dutc",
    "1w": "1Wutc",
}


async def _fetch_okx_public_klines(
    session: aiohttp.ClientSession,
    symbol: str,
    interval: str,
    limit: int,
) -> list:
    clean = symbol.strip().upper().split(":")[0]
    base, quote = clean.split("/", 1) if "/" in clean else (clean, "USDT")
    okx_bar = _OKX_BAR_MAP.get(interval, "1H")
    capped = max(10, min(int(limit or 120), 300))
    # Prefer OKX Perpetual SWAP first, then OKX Spot
    for inst_id in (f"{base}-{quote}-SWAP", f"{base}-{quote}"):
        url = f"https://www.okx.com/api/v5/market/candles?instId={inst_id}&bar={okx_bar}&limit={capped}"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    continue
                payload = json.loads(await resp.text())
                rows = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(rows, list) and len(rows) >= 2:
                    return [
                        [int(c[0]), float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5])]
                        for c in reversed(rows)
                        if isinstance(c, list) and len(c) >= 6
                    ]
        except Exception:
            continue
    return []


async def fetch_public_klines(
    symbol: str,
    timeframe: str,
    limit: int = 120,
    *,
    exchange: str = "binance",
) -> list:
    """Fetch public live klines across Crypto (Binance Perp/Spot & OKX SWAP/Spot) and Equities."""
    if _is_equity(symbol):
        return await _fetch_equity_gtimg_klines(symbol, limit=limit)
    pair = _spot_symbol(symbol)
    interval = _kline_interval(timeframe)
    timeout = aiohttp.ClientTimeout(total=12)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    ex_low = (exchange or "binance").strip().lower()
    binance_urls = (
        f"https://fapi.binance.com/fapi/v1/klines?symbol={pair}&interval={interval}&limit={limit}",
        f"{LIVE_REST_BASE}/v3/klines?symbol={pair}&interval={interval}&limit={limit}",
    )

    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            if ex_low == "okx":
                okx_rows = await _fetch_okx_public_klines(session, symbol, interval, limit)
                if okx_rows:
                    return okx_rows

            for url in binance_urls:
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            continue
                        rows = json.loads(await resp.text())
                        if isinstance(rows, list) and len(rows) >= 2:
                            return rows
                except Exception:
                    continue

            if ex_low != "okx":
                okx_rows = await _fetch_okx_public_klines(session, symbol, interval, limit)
                if okx_rows:
                    return okx_rows
    except Exception:
        pass
    # Fallback via MarketDataService (OKX / Bitget / SQLite cache)
    from app.services.market_data import market_data_service

    bars = await market_data_service.get_ohlcv(symbol, timeframe=interval, limit=limit)
    if len(bars) >= 2:
        return [
            [b["timestamp"], b["open"], b["high"], b["low"], b["close"], b["volume"]]
            for b in bars
        ]
    raise RuntimeError("public klines returned no window")


def _compute_kline_metrics(symbol: str, timeframe: str, rows: list) -> dict[str, Any]:
    """Compute structured OHLCV & indicator metrics from live kline rows."""
    closes = [float(r[4]) for r in rows]
    highs = [float(r[2]) for r in rows]
    lows = [float(r[3]) for r in rows]
    vols = [float(r[5]) for r in rows]

    def _ema(vals: list[float], period: int) -> float:
        k = 2.0 / (period + 1)
        val = vals[0]
        for v in vals[1:]:
            val = v * k + val * (1.0 - k)
        return val

    def _rsi(vals: list[float], period: int = 14) -> float:
        if len(vals) < period + 1:
            return 50.0
        gains, losses = [], []
        for i in range(-period, 0):
            diff = vals[i] - vals[i - 1]
            gains.append(max(diff, 0.0))
            losses.append(max(-diff, 0.0))
        avg_g = sum(gains) / period
        avg_l = sum(losses) / period
        if avg_l == 0:
            return 100.0
        rs = avg_g / avg_l
        return 100.0 - (100.0 / (1.0 + rs))

    first_close, last_close = closes[0], closes[-1]
    change_pct = ((last_close - first_close) / first_close * 100.0) if first_close else 0.0
    avg_vol = sum(vols[:-1]) / max(len(vols) - 1, 1)
    vol_ratio = vols[-1] / avg_vol if avg_vol > 0 else 1.0
    ema7 = _ema(closes, 7)
    ema25 = _ema(closes, 25)
    rsi14 = _rsi(closes, 14)
    win_high = max(highs)
    win_low = min(lows)
    is_eq = _is_equity(symbol)
    source_label = "腾讯财经前复权日线" if is_eq else "Binance Spot 公开行情"
    raw_last_time = rows[-1][0]
    if isinstance(raw_last_time, (int, float)) and raw_last_time > 1_000_000_000_000:
        bar_time_label = datetime.fromtimestamp(raw_last_time / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    else:
        bar_time_label = str(raw_last_time)
    return {
        "symbol": symbol.upper(),
        "source": source_label,
        "timeframe": "1d" if is_eq else timeframe,
        "bars": len(rows),
        "bar_time": bar_time_label,
        "last_close": round(last_close, 4),
        "first_close": round(first_close, 4),
        "change_pct": round(change_pct, 2),
        "win_high": round(win_high, 4),
        "win_low": round(win_low, 4),
        "ema7": round(ema7, 4),
        "ema25": round(ema25, 4),
        "rsi14": round(rsi14, 1),
        "vol_ratio": round(vol_ratio, 2),
    }


def _summarize_klines_for_prompt(symbol: str, timeframe: str, rows: list) -> str:
    """Compute concise, verifiable OHLCV & indicator snapshot from live klines."""
    m = _compute_kline_metrics(symbol, timeframe, rows)
    recent_bars = [
        f"bar[-{len(rows[-5:]) - i}] ({r[0]}): O={float(r[1]):.4f} H={float(r[2]):.4f} L={float(r[3]):.4f} C={float(r[4]):.4f} V={float(r[5]):.2f}"
        for i, r in enumerate(rows[-5:])
    ]
    source_desc = (
        f"Tencent Finance Public Daily Klines ({symbol.upper()}, daily, {len(rows)} bars)"
        if _is_equity(symbol)
        else f"Binance Spot Public Klines ({_spot_symbol(symbol)}, {timeframe}, {len(rows)} bars)"
    )
    return (
        f"Source: {source_desc}\n"
        f"- Last Close: {m['last_close']:.4f} | Window Open Close: {m['first_close']:.4f} | Window Change: {m['change_pct']:+.2f}%\n"
        f"- Window High: {m['win_high']:.4f} | Window Low: {m['win_low']:.4f}\n"
        f"- EMA(7): {m['ema7']:.4f} vs EMA(25): {m['ema25']:.4f} | RSI(14): {m['rsi14']:.1f} | Latest Vol Ratio vs Avg: {m['vol_ratio']:.2f}x\n"
        f"- Recent 5 bars:\n  " + "\n  ".join(recent_bars)
    )


async def _fetch_macro_anchor_summary(timeframe: str) -> tuple[str, dict[str, Any]]:
    """Fetch cross-market benchmark snapshots for MACRO / free-form consultation queries."""
    anchors = [
        ("SPY", "标普500 ETF (美股)"),
        ("QQQ", "纳斯达克100 ETF (科技)"),
        ("510300.SH", "沪深300 ETF (A股)"),
        ("02800.HK", "盈富基金 (港股)"),
        ("BTC/USDT", "比特币现货 (Crypto)"),
    ]
    results = await asyncio.gather(
        *(fetch_public_klines(sym, timeframe) for sym, _ in anchors),
        return_exceptions=True,
    )
    lines: list[str] = [
        "Cross-Market Macro Anchor Snapshot (concurrent live index/benchmark close & 30-bar change):"
    ]
    summary_metrics: dict[str, Any] = {
        "symbol": "MACRO",
        "source": "跨市场多指数/ETF实时聚合 (SPY / QQQ / 510300.SH / 02800.HK / BTC)",
        "timeframe": "1d",
        "bars": 0,
        "bar_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "last_close": 0.0,
        "first_close": 0.0,
        "change_pct": 0.0,
        "win_high": 0.0,
        "win_low": 0.0,
        "ema7": 0.0,
        "ema25": 0.0,
        "rsi14": 50.0,
        "vol_ratio": 1.0,
        "anchors": [],
    }
    for (sym, desc), res in zip(anchors, results):
        if isinstance(res, Exception) or not isinstance(res, list) or len(res) < 2:
            continue
        m = _compute_kline_metrics(sym, timeframe, res)
        lines.append(
            f"- {sym} ({desc}): Close={m['last_close']:.2f}, 30-bar={m['change_pct']:+.2f}%, EMA7={m['ema7']:.2f} vs EMA25={m['ema25']:.2f}, RSI14={m['rsi14']:.1f}"
        )
        summary_metrics["anchors"].append({
            "symbol": sym,
            "label": desc,
            "last_close": m["last_close"],
            "change_pct": m["change_pct"],
            "rsi14": m["rsi14"],
        })
        if summary_metrics["bars"] == 0:
            summary_metrics["bars"] = m["bars"]
            summary_metrics["last_close"] = m["last_close"]
            summary_metrics["first_close"] = m["first_close"]
            summary_metrics["change_pct"] = m["change_pct"]
            summary_metrics["win_high"] = m["win_high"]
            summary_metrics["win_low"] = m["win_low"]
            summary_metrics["ema7"] = m["ema7"]
            summary_metrics["ema25"] = m["ema25"]
            summary_metrics["rsi14"] = m["rsi14"]
            summary_metrics["vol_ratio"] = m["vol_ratio"]

    if len(lines) == 1:
        lines.append("- Live benchmark feeds temporarily unavailable; synthesize carefully from macro reasoning and note data gaps.")
    return "\n".join(lines), summary_metrics


async def _fetch_sector_anchor_summary(sector_symbol: str, timeframe: str) -> tuple[str, dict[str, Any]]:
    """Fetch constituent snapshots for a `SECTOR:<sector_id>` basket concurrently."""
    sec_id = sector_symbol.split(":", 1)[1] if ":" in sector_symbol else sector_symbol
    sec_meta = get_sector_meta(sec_id)
    if sec_meta is None:
        return await _fetch_macro_anchor_summary(timeframe)

    tickers: list[str] = list(sec_meta["tickers"])[:5]
    results = await asyncio.gather(
        *(fetch_public_klines(sym, timeframe) for sym in tickers),
        return_exceptions=True,
    )
    lines: list[str] = [
        f"Sector Basket Snapshot [{sec_meta['name']} / {sec_meta['market_id']}] (concurrent constituent metrics):"
    ]
    summary_metrics: dict[str, Any] = {
        "symbol": sector_symbol,
        "sector_id": sec_meta["id"],
        "sector_name": sec_meta["name"],
        "source": f"行业板块多标的聚合 ({sec_meta['name']}: {', '.join(tickers[:4])})",
        "timeframe": timeframe,
        "bars": 0,
        "bar_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "last_close": 0.0,
        "first_close": 0.0,
        "change_pct": 0.0,
        "win_high": 0.0,
        "win_low": 0.0,
        "ema7": 0.0,
        "ema25": 0.0,
        "rsi14": 50.0,
        "vol_ratio": 1.0,
        "anchors": [],
    }
    chg_sum = 0.0
    for sym, res in zip(tickers, results):
        if isinstance(res, Exception) or not isinstance(res, list) or len(res) < 2:
            continue
        m = _compute_kline_metrics(sym, timeframe, res)
        chg_sum += m["change_pct"]
        lines.append(
            f"- {sym}: Close={m['last_close']:.2f}, 30-bar={m['change_pct']:+.2f}%, EMA7={m['ema7']:.2f} vs EMA25={m['ema25']:.2f}, RSI14={m['rsi14']:.1f}, VolRatio={m['vol_ratio']:.2f}x"
        )
        summary_metrics["anchors"].append({
            "symbol": sym,
            "label": sec_meta["name"],
            "last_close": m["last_close"],
            "change_pct": m["change_pct"],
            "rsi14": m["rsi14"],
        })
        if summary_metrics["bars"] == 0:
            summary_metrics["bars"] = m["bars"]
            summary_metrics["last_close"] = m["last_close"]
            summary_metrics["first_close"] = m["first_close"]
            summary_metrics["win_high"] = m["win_high"]
            summary_metrics["win_low"] = m["win_low"]
            summary_metrics["ema7"] = m["ema7"]
            summary_metrics["ema25"] = m["ema25"]
            summary_metrics["rsi14"] = m["rsi14"]
            summary_metrics["vol_ratio"] = m["vol_ratio"]

    if summary_metrics["anchors"]:
        summary_metrics["change_pct"] = round(chg_sum / len(summary_metrics["anchors"]), 2)
    else:
        lines.append(f"- Sector constituents ({', '.join(tickers)}) live klines unavailable; evaluate from sector fundamentals & relative strength.")
    return "\n".join(lines), summary_metrics


async def build_research_report(
    llm_service: LLMService,
    symbol: str,
    market: str,
    timeframe: str,
    analysis_date: str,
    selected_analysts: list[str],
    user_prompt: str | None = None,
    llm_provider: str | None = None,
    max_debate_rounds: int = 1,
    max_risk_rounds: int = 1,
    on_stage: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[ResearchReportData, LLMResponse | None, str, str]:
    """Run LLM research and return (report, llm_response, input_hash, output_hash).

    Fetches real live market klines upfront when available so the LLM reasons
    over observable market facts rather than refusing on date cutoffs.
    Returns degraded report on failure; never raises.
    """
    sym_u = symbol.strip().upper()
    is_sector = sym_u.startswith("SECTOR:")
    is_macro = sym_u in ("MACRO", "ALL-MARKET") or market.strip().lower() == "macro"
    prefetched_rows: list | None = None
    market_metrics: dict[str, Any] | None = None
    market_context = "No live OHLCV snapshot available for this market/symbol; evaluate strictly from known context and state data gaps."
    try:
        if is_sector:
            market_context, market_metrics = await _fetch_sector_anchor_summary(symbol, timeframe)
        elif is_macro:
            market_context, market_metrics = await _fetch_macro_anchor_summary(timeframe)
        else:
            prefetched_rows = await fetch_public_klines(symbol, timeframe)
            market_metrics = _compute_kline_metrics(symbol, timeframe, prefetched_rows)
            market_context = _summarize_klines_for_prompt(symbol, timeframe, prefetched_rows)
    except Exception:
        prefetched_rows = None
        market_metrics = None

    if on_stage is not None:
        on_stage({
            "stage": "llm_synthesizing",
            "market_snapshot": market_metrics,
        })

    clean_q = (user_prompt or "").strip()
    user_question_block = (
        f"User Specific Research Question:\n{clean_q}\n"
        if clean_q
        else f"User Goal: Comprehensive multi-agent analysis and risk review for {symbol}.\n"
    )
    if is_sector:
        user_question_block += (
            "Consultation Scope: Industry / Sector Basket Research (Multi-Constituent Portfolio View). "
            "Compare constituent leaders' relative strength, divergence, capital rotation, and recommend a Top-K basket strategy.\n"
        )
    elif is_macro:
        user_question_block += (
            "Consultation Scope: Global / Cross-Market Macro or Thematic Research (NOT a single crypto coin). "
            "Synthesize policy, liquidity, sector rotation, and cross-asset correlations using the multi-market benchmark snapshot below.\n"
        )

    user_prompt_text = RESEARCH_USER_PROMPT.format(
        symbol=symbol,
        market=market,
        timeframe=timeframe,
        analysis_date=analysis_date,
        user_question_block=user_question_block,
        debate_rounds=max_debate_rounds,
        risk_rounds=max_risk_rounds,
        analysts=", ".join(selected_analysts),
        market_context=market_context,
    )
    input_hash = _sha256(user_prompt_text)

    messages = [
        {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt_text},
    ]

    try:
        llm_response = await llm_service.chat(
            messages,
            temperature=0.3,
            max_tokens=8192,
            provider_name=llm_provider,
        )
    except Exception as exc:
        logger.warning("LLM research call failed (%s): %s", type(exc).__name__, exc)
        raise RuntimeError(f"上游大模型调用失败（{type(exc).__name__}）：{str(exc)[:300]}") from exc

    output_hash = _sha256(llm_response.content)

    try:
        report = _parse_report_json(llm_response.content, symbol, market, timeframe)
    except (json.JSONDecodeError, KeyError, ValueError) as exc:
        logger.warning(
            "Failed to parse LLM research JSON (%s): %s | content_len=%d | preview=%r",
            type(exc).__name__,
            exc,
            len(llm_response.content or ""),
            (llm_response.content or "")[:300],
        )
        raise RuntimeError(f"大模型返回内容无法解析为结构化研报（{type(exc).__name__}）：{str(exc)[:200]}") from exc

    return report, llm_response, input_hash, output_hash

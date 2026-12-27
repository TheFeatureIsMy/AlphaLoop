"""App-Native Research Tool Registry & Evidence Ledger (shared by Multi-Agent Engine & MCP JSON-RPC).

Inspired by TauricResearch/TradingAgents (Apache-2.0) tool/compute/citation architecture,
extended natively with AlphaLoop's proprietary multi-market data, anti-manipulation radar,
signal center, market scanner, factor lab, RAG knowledge base, and decision reflection memory.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class EvidenceEntry:
    evidence_id: str
    tool_name: str
    agent: str
    summary: str
    data: dict[str, Any]
    latency_ms: int
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_trace_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "tool": self.tool_name,
            "agent": self.agent,
            "summary": self.summary,
            "latency_ms": self.latency_ms,
            "created_at": self.created_at,
        }


class EvidenceLedger:
    """Thread-safe sequential citation registry ([E1], [E2], ...) for one research run."""

    def __init__(self) -> None:
        self._entries: list[EvidenceEntry] = []

    def record(
        self,
        *,
        tool_name: str,
        agent: str,
        summary: str,
        data: dict[str, Any],
        latency_ms: int,
    ) -> EvidenceEntry:
        eid = f"E{len(self._entries) + 1}"
        entry = EvidenceEntry(
            evidence_id=eid,
            tool_name=tool_name,
            agent=agent,
            summary=summary,
            data=data,
            latency_ms=latency_ms,
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[EvidenceEntry]:
        return list(self._entries)

    def to_citation_strings(self) -> list[str]:
        return [f"[{e.evidence_id}] ({e.tool_name}) {e.summary}" for e in self._entries]

    def to_trace_list(self) -> list[dict[str, Any]]:
        return [e.to_trace_dict() for e in self._entries]


# ── Tool JSON-Schema definitions (OpenAI Function Calling & MCP compatible) ──

TOOL_DEFINITIONS: dict[str, dict[str, Any]] = {
    "get_price_and_technicals": {
        "name": "get_price_and_technicals",
        "description": (
            "Fetch live OHLCV price history (Binance / EastMoney A-share/HK/US) and compute "
            "deterministic statistics: multi-window returns, annualized volatility, max drawdown, "
            "1-day 95% VaR, EMA-7/20/60, RSI-14, MACD, Bollinger position, and volume ratio."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Ticker e.g. BTC/USDT, 600519.SH, 00700.HK, NVDA"},
                "timeframe": {"type": "string", "default": "1d", "description": "Candle interval: 15m, 1h, 4h, 1d"},
            },
            "required": ["symbol"],
        },
    },
    "get_realtime_news": {
        "name": "get_realtime_news",
        "description": (
            "Fetch real-time breaking news from EastMoney/CLS 7x24 (A/HK/macro Chinese feed) "
            "and CoinTelegraph RSS (Crypto global feed), filtered for the symbol or market."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "crypto"},
                "limit": {"type": "integer", "default": 8},
            },
            "required": ["symbol"],
        },
    },
    "get_sentiment_and_onchain": {
        "name": "get_sentiment_and_onchain",
        "description": (
            "Fetch macro market sentiment (Alternative.me Fear & Greed Index) and on-chain "
            "liquidity/congestion (DefiLlama TVL & Mempool.space BTC fees) or equity breadth."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "crypto"},
            },
            "required": ["symbol"],
        },
    },
    "get_manipulation_radar": {
        "name": "get_manipulation_radar",
        "description": (
            "Query AlphaLoop's proprietary Anti-Manipulation Radar for wash-trading, pump-and-dump "
            "stage, orderbook spoofing, and liquidity trap risk on this symbol."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "crypto"},
            },
            "required": ["symbol"],
        },
    },
    "get_app_signals_and_scanner": {
        "name": "get_app_signals_and_scanner",
        "description": (
            "Query AlphaLoop's Signal Center (active/pending signals, multi-source bull/bear conflicts) "
            "and Market Scanner hits (volume surge, funding squeeze, relative strength leaders)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "crypto"},
            },
            "required": ["symbol"],
        },
    },
    "get_factor_lab_scores": {
        "name": "get_factor_lab_scores",
        "description": (
            "Run AlphaLoop's quantitative Factor Lab (NumPy/Pandas) on live price/volume series "
            "to compute momentum, momentum acceleration, realized volatility ratio, VWAP deviation, "
            "volume-price divergence, Z-score, and Hurst exponent (trending vs mean-reverting regime)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "timeframe": {"type": "string", "default": "1d"},
            },
            "required": ["symbol"],
        },
    },
    "search_rag_knowledge": {
        "name": "search_rag_knowledge",
        "description": (
            "Search the tenant's private RAG Knowledge Base (uploaded PDFs, research reports, "
            "trading playbooks, and discipline notes) for domain-specific rules and historical research."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Chinese or English search query"},
                "top_k": {"type": "integer", "default": 4},
            },
            "required": ["query"],
        },
    },
    "recall_past_decisions": {
        "name": "recall_past_decisions",
        "description": (
            "Recall prior AlphaLoop AI Research Committee ratings and theses for this symbol, "
            "comparing past ratings against subsequent realized market moves for reflection learning."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "limit": {"type": "integer", "default": 4},
            },
            "required": ["symbol"],
        },
    },
    "scan_industry_candidates": {
        "name": "scan_industry_candidates",
        "description": (
            "Scan constituent companies/tokens for a target industry or sector theme, returning real-time "
            "quotes, daily returns, valuation multiples (PE/PB/ROE/market cap), and turnover to discover high-potential companies."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Industry theme or SECTOR:<id>, e.g. 新能源/电池, AI算力/半导体, Crypto Layer1"},
                "market": {"type": "string", "default": "a_share"},
                "limit": {"type": "integer", "default": 6},
            },
            "required": ["query"],
        },
    },
    "scan_market_leaderboard": {
        "name": "scan_market_leaderboard",
        "description": (
            "Scan real-time active market leaderboards (top turnover, volume surge, momentum gainers) "
            "cross-checked against AlphaLoop Scanner hits and Anti-Manipulation Radar to discover short-term trading candidates."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "market": {"type": "string", "default": "a_share"},
                "board_type": {"type": "string", "default": "active", "description": "active | momentum | scanner"},
                "limit": {"type": "integer", "default": 8},
            },
            "required": ["market"],
        },
    },
    "get_crypto_derivatives_and_dex": {
        "name": "get_crypto_derivatives_and_dex",
        "description": (
            "Crypto-exclusive tool: fetches live Binance/OKX perpetual funding rate, open interest, "
            "mark-index basis for CEX pairs, AND live DexScreener on-chain pool liquidity, FDV, "
            "24h buy/sell transaction counts, and chain/DEX venue for emerging DEX tokens."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "asset_subtype": {"type": "string", "default": "crypto_cex"},
                "asset_meta": {"type": "object"},
            },
            "required": ["symbol"],
        },
    },
    "get_equity_fundamentals_and_flow": {
        "name": "get_equity_fundamentals_and_flow",
        "description": (
            "Equity-exclusive tool (A-share/HK/US): fetches live valuation multiples (PE-TTM, PB, ROE, "
            "market cap, YoY net profit growth, turnover rate) and latest official company announcements."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "a_share"},
            },
            "required": ["symbol"],
        },
    },
    "get_asset_profile_and_news": {
        "name": "get_asset_profile_and_news",
        "description": (
            "Fetch asset/project identity (CoinGecko token profile, categories, circulating/total supply, "
            "FDV for crypto; company profile/industry for equities) AND targeted breaking news specifically "
            "about this symbol/project to explain what it is and why it is moving right now."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "crypto"},
                "query": {"type": "string", "default": ""},
            },
            "required": ["symbol"],
        },
    },
}


def openai_tools_for(tool_names: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in tool_names:
        spec = TOOL_DEFINITIONS.get(name)
        if spec:
            out.append({"type": "function", "function": spec})
    return out


def mcp_tools_list() -> list[dict[str, Any]]:
    return [
        {
            "name": spec["name"],
            "description": spec["description"],
            "inputSchema": spec["parameters"],
        }
        for spec in TOOL_DEFINITIONS.values()
    ]


class ResearchToolRegistry:
    """Executes real AlphaLoop data & compute tools and records cited EvidenceEntries."""

    def __init__(
        self,
        db: Session,
        *,
        tenant_id: int | None = None,
        ledger: EvidenceLedger | None = None,
    ) -> None:
        self._db = db
        self._tenant_id = tenant_id
        self.ledger = ledger or EvidenceLedger()
        self._kline_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        agent: str = "coordinator",
    ) -> dict[str, Any]:
        start = time.monotonic()
        handler = getattr(self, f"_tool_{tool_name}", None)
        if handler is None:
            return {"error": f"Unknown tool '{tool_name}'"}
        try:
            data, summary = await handler(arguments or {})
        except Exception as exc:
            logger.warning("Research tool %s failed: %s", tool_name, exc)
            try:
                self._db.rollback()
            except Exception:
                pass
            data = {"status": "error", "error": str(exc)[:200]}
            summary = f"{tool_name} 数据暂不可用：{str(exc)[:100]}"
        latency_ms = int((time.monotonic() - start) * 1000)
        entry = self.ledger.record(
            tool_name=tool_name,
            agent=agent,
            summary=summary,
            data=data,
            latency_ms=latency_ms,
        )
        return {
            "evidence_id": entry.evidence_id,
            "tool": tool_name,
            "summary": summary,
            "data": data,
        }

    @staticmethod
    def _extract_ohlcv(rows: list[Any]) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        vols: list[float] = []
        for r in rows:
            if isinstance(r, dict):
                highs.append(float(r.get("high", r.get("close", 0.0))))
                lows.append(float(r.get("low", r.get("close", 0.0))))
                closes.append(float(r.get("close", 0.0)))
                vols.append(float(r.get("volume", 0.0)))
            elif isinstance(r, (list, tuple)) and len(r) >= 5:
                highs.append(float(r[2]))
                lows.append(float(r[3]))
                closes.append(float(r[4]))
                vols.append(float(r[5]) if len(r) > 5 else 0.0)
        return (
            pd.Series(closes, dtype=float),
            pd.Series(highs, dtype=float),
            pd.Series(lows, dtype=float),
            pd.Series(vols, dtype=float),
        )

    async def _fetch_klines_cached(self, symbol: str, timeframe: str) -> list[Any]:
        key = (symbol.upper(), timeframe)
        if key in self._kline_cache:
            return self._kline_cache[key]
        from app.services.research import report_builder

        rows = await report_builder.fetch_public_klines(symbol, timeframe)
        self._kline_cache[key] = rows or []
        return self._kline_cache[key]

    async def _fetch_equity_fundamentals(self, symbol: str) -> dict[str, Any]:
        """Fetch live equity quote & valuation fundamentals (Eastmoney primary, Tencent fallback)."""
        import aiohttp
        from app.services.equity_market_data import eastmoney_secids, is_equity_symbol, tencent_codes
        from app.services.system_trust import client_ssl_context

        if not is_equity_symbol(symbol):
            return {}
        cache_key = symbol.strip().upper()
        if not hasattr(self, "_equity_meta_cache"):
            self._equity_meta_cache: dict[str, dict[str, Any]] = {}
        if cache_key in self._equity_meta_cache:
            return self._equity_meta_cache[cache_key]

        meta: dict[str, Any] = {}
        timeout = aiohttp.ClientTimeout(total=6)
        hdrs = {"User-Agent": "Mozilla/5.0 AlphaLoop/2.5", "Referer": "https://quote.eastmoney.com/"}
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            # 1. Eastmoney stock fundamentals & live quote
            for secid in eastmoney_secids(cache_key)[:2]:
                try:
                    url = (
                        "https://push2.eastmoney.com/api/qt/stock/get?"
                        f"secid={secid}&fltt=2&fields=f57,f58,f43,f170,f162,f167,f116,f117,f168,f127,f128,f173,f183,f184"
                    )
                    async with session.get(url, headers=hdrs) as resp:
                        if resp.status != 200:
                            continue
                        payload = await resp.json(content_type=None)
                        d = (payload or {}).get("data")
                        if not isinstance(d, dict) or not d.get("f58"):
                            continue
                        def _f(k: str) -> float | None:
                            v = d.get(k)
                            if v in (None, "", "-"):
                                return None
                            try:
                                return float(v)
                            except (TypeError, ValueError):
                                return None
                        meta = {
                            "name": str(d.get("f58") or "").strip(),
                            "industry": str(d.get("f127") or "").strip(),
                            "region": str(d.get("f128") or "").strip(),
                            "live_price": _f("f43"),
                            "daily_change_pct": _f("f170"),
                            "pe_dynamic": _f("f162"),
                            "pb": _f("f167"),
                            "roe_pct": _f("f173"),
                            "turnover_rate_pct": _f("f168"),
                            "market_cap_yi": round(_f("f116") / 1e8, 2) if _f("f116") else None,
                            "float_cap_yi": round(_f("f117") / 1e8, 2) if _f("f117") else None,
                            "revenue_yi": round(_f("f183") / 1e8, 2) if _f("f183") else None,
                            "net_profit_yoy_pct": round(_f("f184"), 2) if _f("f184") is not None else None,
                        }
                        break
                except Exception:
                    continue

            # 2. Tencent qt quote for limit-up/limit-down & PE(TTM) enrichment or fallback
            for code in tencent_codes(cache_key)[:1]:
                try:
                    async with session.get(f"https://qt.gtimg.cn/q={code}", headers=hdrs) as resp:
                        if resp.status != 200:
                            continue
                        raw = (await resp.read()).decode("gbk", errors="replace")
                        parts = raw.split("~")
                        if len(parts) < 49:
                            continue
                        def _p(idx: int) -> float | None:
                            try:
                                val = parts[idx].strip()
                                return float(val) if val else None
                            except Exception:
                                return None
                        if not meta.get("name") and parts[1].strip():
                            meta["name"] = parts[1].strip()
                        if meta.get("live_price") is None:
                            meta["live_price"] = _p(3)
                        if meta.get("daily_change_pct") is None:
                            meta["daily_change_pct"] = _p(32)
                        if _p(39) is not None:
                            meta["pe_ttm"] = _p(39)
                        if meta.get("pb") is None:
                            meta["pb"] = _p(46)
                        if meta.get("market_cap_yi") is None:
                            meta["market_cap_yi"] = _p(45)
                        if _p(47) is not None:
                            meta["limit_up_price"] = _p(47)
                        if _p(48) is not None:
                            meta["limit_down_price"] = _p(48)
                        break
                except Exception:
                    continue

        self._equity_meta_cache[cache_key] = meta
        return meta

    async def _tool_get_price_and_technicals(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        symbol = str(args.get("symbol") or "BTC/USDT").strip()
        timeframe = str(args.get("timeframe") or "1d").strip()
        rows = await self._fetch_klines_cached(symbol, timeframe)
        if not rows:
            return {"symbol": symbol, "timeframe": timeframe, "bars": 0}, f"{symbol} ({timeframe}) 暂无实时 K 线返回"

        closes, highs, lows, vols = self._extract_ohlcv(rows)
        if len(closes) == 0:
            return {"symbol": symbol, "timeframe": timeframe, "bars": 0}, f"{symbol} ({timeframe}) K 线格式为空"

        last_close = float(closes.iloc[-1])
        ret_1 = float((closes.iloc[-1] / closes.iloc[-2] - 1.0) * 100.0) if len(closes) >= 2 else 0.0
        ret_5 = float((closes.iloc[-1] / closes.iloc[-min(6, len(closes))] - 1.0) * 100.0) if len(closes) >= 2 else 0.0
        ret_20 = float((closes.iloc[-1] / closes.iloc[-min(21, len(closes))] - 1.0) * 100.0) if len(closes) >= 2 else 0.0
        ret_win = float((closes.iloc[-1] / closes.iloc[0] - 1.0) * 100.0) if closes.iloc[0] > 0 else 0.0

        log_rets = np.log(closes / closes.shift(1)).dropna()
        ann_factor = 365.0 if "/" in symbol else 252.0
        ann_vol = float(log_rets.std() * math.sqrt(ann_factor) * 100.0) if len(log_rets) >= 5 else 0.0
        var_95 = float(np.percentile(log_rets, 5) * 100.0) if len(log_rets) >= 10 else 0.0

        running_max = closes.cummax()
        drawdowns = (closes - running_max) / running_max.replace(0, np.nan)
        max_dd_pct = float(drawdowns.min() * 100.0) if len(drawdowns) else 0.0
        cur_dd_pct = float(drawdowns.iloc[-1] * 100.0) if len(drawdowns) else 0.0

        ema7 = float(closes.ewm(span=7, adjust=False).mean().iloc[-1])
        ema20 = float(closes.ewm(span=20, adjust=False).mean().iloc[-1])
        ema60 = float(closes.ewm(span=min(60, len(closes)), adjust=False).mean().iloc[-1])

        delta = closes.diff()
        gain = delta.where(delta > 0, 0.0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0.0)).rolling(14).mean()
        rs = gain / loss.clip(lower=1e-10)
        rsi14 = float((100 - 100 / (1 + rs)).iloc[-1]) if len(closes) >= 15 else 50.0

        macd_line = closes.ewm(span=12, adjust=False).mean() - closes.ewm(span=26, adjust=False).mean()
        macd_sig = macd_line.ewm(span=9, adjust=False).mean()
        macd_hist = float((macd_line - macd_sig).iloc[-1])

        vol_ma = float(vols.tail(20).mean()) if len(vols) else 0.0
        vol_ratio = float(vols.iloc[-1] / vol_ma) if vol_ma > 0 else 1.0

        eq_meta = await self._fetch_equity_fundamentals(symbol)
        daily_chg = eq_meta.get("daily_change_pct") if eq_meta.get("daily_change_pct") is not None else round(ret_1, 2)

        data: dict[str, Any] = {
            "symbol": symbol,
            "timeframe": timeframe,
            "bars": len(rows),
            "last_close": round(last_close, 6 if last_close < 1 else 2),
            "daily_change_pct": round(float(daily_chg), 2),
            "window_high": round(float(highs.max()), 6 if last_close < 1 else 2),
            "window_low": round(float(lows.min()), 6 if last_close < 1 else 2),
            "ret_5_pct": round(ret_5, 2),
            "ret_20_pct": round(ret_20, 2),
            "ret_window_pct": round(ret_win, 2),
            "annualized_vol_pct": round(ann_vol, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "current_drawdown_pct": round(cur_dd_pct, 2),
            "var_95_1bar_pct": round(var_95, 2),
            "ema7": round(ema7, 6 if last_close < 1 else 2),
            "ema20": round(ema20, 6 if last_close < 1 else 2),
            "ema60": round(ema60, 6 if last_close < 1 else 2),
            "rsi14": round(rsi14, 1),
            "macd_hist": round(macd_hist, 6 if last_close < 1 else 4),
            "volume_ratio": round(vol_ratio, 2),
        }
        fund_parts: list[str] = []
        if eq_meta:
            data["fundamentals"] = eq_meta
            if eq_meta.get("name"):
                fund_parts.append(f"{eq_meta['name']}" + (f"({eq_meta['industry']})" if eq_meta.get("industry") else ""))
            if eq_meta.get("pe_ttm") is not None or eq_meta.get("pe_dynamic") is not None:
                pe = eq_meta.get("pe_ttm") if eq_meta.get("pe_ttm") is not None else eq_meta.get("pe_dynamic")
                fund_parts.append(f"PE={pe:.1f}")
            if eq_meta.get("pb") is not None:
                fund_parts.append(f"PB={eq_meta['pb']:.2f}")
            if eq_meta.get("roe_pct") is not None:
                fund_parts.append(f"ROE={eq_meta['roe_pct']:.1f}%")
            if eq_meta.get("market_cap_yi") is not None:
                fund_parts.append(f"总市值={eq_meta['market_cap_yi']:.0f}亿")
            if eq_meta.get("net_profit_yoy_pct") is not None:
                fund_parts.append(f"净利同比={eq_meta['net_profit_yoy_pct']:+.1f}%")
            if eq_meta.get("limit_up_price") is not None and eq_meta.get("limit_down_price") is not None:
                fund_parts.append(f"涨跌停={eq_meta['limit_up_price']}/{eq_meta['limit_down_price']}")

        fund_str = ("；基本面：" + "、".join(fund_parts)) if fund_parts else ""
        summary = (
            f"{symbol}({timeframe}, {len(rows)}根) 现价 {data['last_close']}（当日 {data['daily_change_pct']:+.2f}%），"
            f"近5/20期涨跌 {ret_5:+.2f}%/{ret_20:+.2f}%，窗口高低 {data['window_high']}/{data['window_low']}，"
            f"RSI14={rsi14:.1f}，EMA7/20/60={data['ema7']}/{data['ema20']}/{data['ema60']}，"
            f"年化波动率 {ann_vol:.1f}%，最大回撤 {max_dd_pct:.1f}%，量比 {vol_ratio:.2f}x{fund_str}"
        )
        return data, summary

    async def _tool_get_realtime_news(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "crypto").strip().lower()
        limit = max(3, min(int(args.get("limit") or 8), 15))
        items: list[dict[str, Any]] = []
        base_token = symbol.split("/")[0].split(".")[0]
        eq_meta = await self._fetch_equity_fundamentals(symbol)
        cn_name = str(eq_meta.get("name") or "").strip()
        cn_industry = str(eq_meta.get("industry") or "").strip()

        # 1. Stock-specific official announcements for A-shares (Eastmoney)
        if market in ("a_share", "all") and base_token.isdigit() and len(base_token) == 6:
            try:
                aurl = (
                    "https://np-anotice-stock.eastmoney.com/api/security/ann"
                    f"?page_size=6&page_index=1&ann_type=A&client_source=web&stock_list={base_token}&f_node=0&s_node=0"
                )
                timeout = aiohttp.ClientTimeout(total=6)
                connector = aiohttp.TCPConnector(ssl=client_ssl_context())
                async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                    async with session.get(aurl, headers={"User-Agent": "Mozilla/5.0 AlphaLoop/2.5"}) as resp:
                        if resp.status == 200:
                            adata = await resp.json(content_type=None)
                            for row in ((adata or {}).get("data") or {}).get("list") or []:
                                title = str(row.get("title") or "").strip()
                                if title:
                                    items.append({
                                        "source": "上市公司公告",
                                        "title": title[:140],
                                        "published_at": str(row.get("notice_date") or row.get("display_time") or "")[:19],
                                        "direct": True,
                                    })
            except Exception as exc:
                logger.debug("Eastmoney announcements fetch skipped for %s: %s", symbol, exc)

        # 2. EastMoney 7x24 Chinese breaking financial telegraph
        if market in ("a_share", "hk_stock", "macro", "all"):
            try:
                from app.services.providers.categories.news.cls_cn import CLSNewsProvider

                cls_res = await CLSNewsProvider().fetch_symbol_sentiment_feed({}, {"limit": 15}, symbol)
                for it in (cls_res or {}).get("items") or []:
                    title = str(it.get("title") or "").strip()
                    if title:
                        items.append({
                            "source": "东方财富7×24",
                            "title": title[:140],
                            "published_at": str(it.get("published_at") or ""),
                            "direct": False,
                        })
            except Exception as exc:
                logger.debug("CLSNewsProvider fetch skipped: %s", exc)

        # 3. CoinTelegraph RSS for Crypto / Global / US
        if market in ("crypto", "all", "macro", "us_stock"):
            try:
                from app.services.providers.categories.news.crypto_rss import CryptoRSSProvider

                rss_res = await CryptoRSSProvider().fetch_symbol_sentiment_feed({}, {"limit": 10}, symbol)
                for it in (rss_res or {}).get("items") or []:
                    title = str(it.get("title") or "").strip()
                    if title:
                        items.append({
                            "source": "CoinTelegraph",
                            "title": title[:140],
                            "published_at": str(it.get("published_at") or ""),
                            "direct": False,
                        })
            except Exception as exc:
                logger.debug("CryptoRSSProvider fetch skipped: %s", exc)

        match_tokens = [t.lower() for t in (base_token, cn_name, cn_industry) if t and len(t) >= 2]
        matched = [
            i for i in items
            if i.get("direct") or any(tok in i["title"].lower() for tok in match_tokens)
        ]
        selected = (matched + [i for i in items if i not in matched])[:limit]
        clean_selected = [{k: v for k, v in i.items() if k != "direct"} for i in selected]
        data = {
            "symbol": symbol,
            "name": cn_name,
            "market": market,
            "direct_mentions": len(matched),
            "headlines": clean_selected,
        }
        top_title = clean_selected[0]["title"][:60] if clean_selected else "暂无匹配快讯"
        summary = f"拉取 {len(clean_selected)} 条实时快讯与公告（直接相关 {len(matched)} 条）；最新：{top_title}"
        return data, summary

    async def _tool_get_sentiment_and_onchain(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip()
        market = str(args.get("market") or "crypto").strip().lower()
        out: dict[str, Any] = {"market": market}
        parts: list[str] = []

        # 1. Equity benchmark breadth & index sentiment for A-Share / HK / US
        if market in ("a_share", "hk_stock", "us_stock", "macro", "all"):
            bench_codes = (
                "sh000001,sz399006,sz399001"
                if market == "a_share"
                else "hkHSI,hkHSTECH"
                if market == "hk_stock"
                else "usSPY,usQQQ"
                if market == "us_stock"
                else "sh000001,sz399006,usSPY"
            )
            try:
                timeout = aiohttp.ClientTimeout(total=5)
                connector = aiohttp.TCPConnector(ssl=client_ssl_context())
                async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                    async with session.get(f"https://qt.gtimg.cn/q={bench_codes}") as resp:
                        if resp.status == 200:
                            raw = (await resp.read()).decode("gbk", errors="replace")
                            indices: list[dict[str, Any]] = []
                            for line in raw.splitlines():
                                p = line.split("~")
                                if len(p) > 32 and p[1].strip():
                                    indices.append({
                                        "name": p[1].strip(),
                                        "price": p[3].strip(),
                                        "change_pct": p[32].strip(),
                                    })
                            if indices:
                                out["market_indices"] = indices
                                idx_str = " / ".join(f"{x['name']} {x['price']}({x['change_pct']}%)" for x in indices)
                                parts.append(f"大盘情绪：{idx_str}")
            except Exception as exc:
                logger.debug("Benchmark index snapshot skipped: %s", exc)

        # 2. Alternative.me Crypto Fear & Greed Index
        if market in ("crypto", "all", "macro"):
            try:
                from app.services.providers.categories.social.fear_greed import FearGreedProvider

                fg = await FearGreedProvider().fetch_symbol_sentiment_feed({}, {"limit": 3}, symbol)
                if fg and fg.get("texts"):
                    out["fear_greed"] = fg
                    parts.append(str(fg["texts"][0]))
            except Exception as exc:
                logger.debug("FearGreedProvider fetch skipped: %s", exc)

        # 3. DefiLlama TVL & Mempool BTC fees
        if market in ("crypto", "all"):
            try:
                from app.services.providers.categories.onchain.defillama import DefiLlamaOnchainProvider

                dl = await DefiLlamaOnchainProvider().fetch_onchain_metrics({}, {}, symbol)
                if dl:
                    out["onchain"] = dl
                    tvl = dl.get("total_defi_tvl_usd")
                    fee = dl.get("btc_fastest_fee_sat_vb")
                    if tvl:
                        parts.append(f"全链TVL ${tvl / 1e9:.1f}B")
                    if fee is not None:
                        parts.append(f"BTC链上费率 {fee} sat/vB")
            except Exception as exc:
                logger.debug("DefiLlamaOnchainProvider fetch skipped: %s", exc)

        summary = "；".join(parts) if parts else "已探测情绪与链上公开源，当前无显著异动读数"
        return out, summary

    async def _tool_get_manipulation_radar(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from app.domain.manipulation import ManipulationCaseRecord

        symbol = str(args.get("symbol") or "").strip().upper()
        base = symbol.split("/")[0].split(".")[0]
        case_q = self._db.query(ManipulationCaseRecord).filter(
            ManipulationCaseRecord.symbol.ilike(f"%{base}%")
        )
        if self._tenant_id is None:
            case_q = case_q.filter(ManipulationCaseRecord.tenant_id.is_(None))
        else:
            case_q = case_q.filter(ManipulationCaseRecord.tenant_id == self._tenant_id)
        rows = (
            case_q
            .order_by(ManipulationCaseRecord.updated_at.desc())
            .limit(5)
            .all()
        )
        cases = [
            {
                "case_id": str(r.id),
                "symbol": r.symbol,
                "stage": r.manipulation_type,
                "lifecycle_stage": r.lifecycle_stage,
                "confidence": float(r.confidence or 0.0),
                "source": r.source,
            }
            for r in rows
        ]
        if cases:
            top = cases[0]
            risk_score = max(65, int(round(top["confidence"] * 100)))
            stage_label = f"{top['stage']} ({top['lifecycle_stage']})"
            summary = (
                f"反操纵雷达命中 {len(cases)} 条历史/活跃案例（风险分 {risk_score}/100）："
                f"最新 {top['symbol']} 处于 {stage_label}"
            )
            return {
                "symbol": symbol,
                "risk_score": risk_score,
                "live_stage": top["lifecycle_stage"] or top["stage"],
                "cases": cases,
                "drivers": [f"命中历史案例：{top['stage']}"],
            }, summary

        # Compute deterministic live manipulation & crowding score from cached klines when no DB case exists
        live_score = 18
        drivers: list[str] = []
        cached_rows = None
        for (k_sym, _k_tf), k_rows in self._kline_cache.items():
            if k_sym == symbol or k_sym.split("/")[0] == base:
                cached_rows = k_rows
                break
        if cached_rows and len(cached_rows) >= 15:
            closes, highs, lows, vols = self._extract_ohlcv(cached_rows)
            if len(closes) >= 15:
                ret1 = abs(float(closes.iloc[-1] / closes.iloc[-2] - 1.0) * 100.0) if closes.iloc[-2] > 0 else 0.0
                avg_v = float(vols.tail(20).mean()) if len(vols) else 0.0
                vratio = float(vols.iloc[-1] / avg_v) if avg_v > 0 else 1.0
                bar_range = float(highs.iloc[-1] - lows.iloc[-1])
                upper_wick_ratio = (
                    float(highs.iloc[-1] - max(float(closes.iloc[-1]), float(closes.iloc[-2]))) / bar_range
                    if bar_range > 0
                    else 0.0
                )
                delta = closes.diff()
                gain = delta.clip(lower=0).rolling(14).mean().iloc[-1]
                loss = (-delta.clip(upper=0)).rolling(14).mean().iloc[-1]
                rsi14 = 100.0 - (100.0 / (1.0 + gain / loss)) if loss > 0 else 50.0
                if ret1 >= 30:
                    live_score += 28
                    drivers.append(f"单日异动幅度 {ret1:.1f}%（极端脉冲）")
                elif ret1 >= 12:
                    live_score += 14
                    drivers.append(f"单日波动幅度 {ret1:.1f}%")
                if vratio >= 4.0:
                    live_score += 20
                    drivers.append(f"量比飙升至 {vratio:.1f}x（高度警惕拉高派发/插针）")
                elif vratio >= 2.2:
                    live_score += 10
                    drivers.append(f"放量 {vratio:.1f}x")
                if rsi14 >= 78 or rsi14 <= 22:
                    live_score += 14
                    drivers.append(f"RSI14={rsi14:.1f} 处于极端情绪区")
                if upper_wick_ratio >= 0.45 and vratio >= 2.0:
                    live_score += 12
                    drivers.append(f"放量长上影占比 {upper_wick_ratio * 100:.0f}%（上方抛压明显）")
        live_score = max(5, min(95, live_score))
        live_stage = (
            "pump_distribution_warning"
            if live_score >= 70
            else "crowded_overheat"
            if live_score >= 50
            else "elevated_momentum"
            if live_score >= 32
            else "normal"
        )
        stage_cn = {
            "pump_distribution_warning": "高危脉冲/拉砸预警",
            "crowded_overheat": "短线拥挤过热",
            "elevated_momentum": "动能抬升（需防洗盘）",
            "normal": "常态低操纵风险",
        }[live_stage]
        driver_txt = "；".join(drivers) if drivers else "量价与波幅处于常态区间"
        summary = f"反操纵雷达实时评分 {live_score}/100（阶段：{stage_cn}；历史入库案例 0 条）：{driver_txt}"
        return {
            "symbol": symbol,
            "risk_score": live_score,
            "live_stage": live_stage,
            "stage_label": stage_cn,
            "cases": [],
            "drivers": drivers,
        }, summary

    async def _tool_get_app_signals_and_scanner(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from app.domain.signal import Signal
        from app.models.scanner import MarketScannerHit

        symbol = str(args.get("symbol") or "").strip().upper()
        base = symbol.split("/")[0].split(".")[0]
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)

        sigs = (
            self._db.query(Signal)
            .filter(Signal.symbol.ilike(f"%{base}%"), Signal.created_at >= cutoff)
            .order_by(Signal.created_at.desc())
            .limit(8)
            .all()
        )
        hits_q = self._db.query(MarketScannerHit).filter(
            MarketScannerHit.symbol.ilike(f"%{base}%")
        )
        if self._tenant_id is None:
            hits_q = hits_q.filter(MarketScannerHit.tenant_id.is_(None))
        else:
            hits_q = hits_q.filter(MarketScannerHit.tenant_id == self._tenant_id)
        hits = (
            hits_q
            .order_by(MarketScannerHit.detected_at.desc())
            .limit(5)
            .all()
        )

        sig_list = [
            {
                "source_type": s.source_type,
                "symbol": s.symbol,
                "direction": s.direction,
                "status": s.status,
                "confidence": float(s.confidence or 0.0),
                "score": float(s.score) if s.score is not None else None,
            }
            for s in sigs
        ]
        hit_list = [
            {
                "preset_id": h.preset_id,
                "symbol": h.symbol,
                "direction": h.direction,
                "score": float(h.score or 0.0),
                "volume_ratio": float(h.volume_ratio or 1.0),
                "funding_rate": h.funding_rate,
            }
            for h in hits
        ]
        longs = sum(1 for s in sig_list if s["direction"] == "long")
        shorts = sum(1 for s in sig_list if s["direction"] == "short")
        conflict = longs > 0 and shorts > 0
        summary = (
            f"信号中心近7日 {len(sig_list)} 条信号（多 {longs} / 空 {shorts}"
            f"{' · 存在多空冲突' if conflict else ''}），全市场扫描命中 {len(hit_list)} 次"
        )
        return {
            "symbol": symbol,
            "signals": sig_list,
            "scanner_hits": hit_list,
            "has_bull_bear_conflict": conflict,
        }, summary

    async def _tool_get_factor_lab_scores(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from app.services import factor_research as fr

        symbol = str(args.get("symbol") or "BTC/USDT").strip()
        timeframe = str(args.get("timeframe") or "1d").strip()
        rows = await self._fetch_klines_cached(symbol, timeframe)
        if len(rows) < 25:
            return {"symbol": symbol, "available": False}, f"因子实验室样本不足（仅 {len(rows)} 根 K 线）"

        close, high, low, vol = self._extract_ohlcv(rows)

        def _last(series: pd.Series) -> float | None:
            clean = series.dropna()
            return round(float(clean.iloc[-1]), 4) if len(clean) else None

        mom_20 = _last(fr.momentum(close, 20))
        mom_acc = _last(fr.momentum_acceleration(close, 5, 20))
        vol_ratio = _last(fr.volatility_ratio(close, 5, 20))
        vwap_dev = _last(fr.vwap_deviation(close, vol, 20))
        vp_div = _last(fr.volume_price_divergence(close, vol, 20))
        z = _last(fr.z_score(close, 20))
        hurst = _last(fr.hurst_exponent(close, min(60, max(20, len(close) - 5)))) if len(close) >= 35 else None
        # Qlib Alpha158 microstructure signals
        a158_rsv20 = _last(fr.alpha158_rsv20(high, low, close, 20))
        a158_corr_pv20 = _last(fr.alpha158_corr_pv20(close, vol, 20))
        a158_imxd20 = _last(fr.alpha158_imxd20(high, low, 20))
        a158_std20 = _last(fr.alpha158_std20(close, 20))

        regime = "趋势市" if (hurst is not None and hurst > 0.55) else "均值回归/震荡" if (hurst is not None and hurst < 0.45) else "随机漫步/过渡"
        data = {
            "symbol": symbol,
            "available": True,
            "momentum_20": mom_20,
            "momentum_acceleration": mom_acc,
            "volatility_ratio_5_20": vol_ratio,
            "vwap_deviation": vwap_dev,
            "volume_price_divergence": vp_div,
            "z_score_20": z,
            "hurst_exponent": hurst,
            "alpha158_rsv20": a158_rsv20,
            "alpha158_corr_pv20": a158_corr_pv20,
            "alpha158_imxd20": a158_imxd20,
            "alpha158_std20": a158_std20,
            "regime": regime,
        }
        summary = (
            f"因子实验室+Qlib Alpha158 测算：20期动量={mom_20}，Z-Score={z}，"
            f"Alpha158 RSV20={a158_rsv20} / 量价相关={a158_corr_pv20} / IMXD20={a158_imxd20}，"
            f"Hurst={hurst}（判定：{regime}）"
        )
        return data, summary

    async def _tool_search_rag_knowledge(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from app.models.ai import KnowledgeChunk, KnowledgeDocument
        from app.services.rag_retrieval import rank_chunks_bm25

        query = str(args.get("query") or "").strip()
        top_k = max(1, min(int(args.get("top_k") or 4), 8))
        doc_q = self._db.query(KnowledgeDocument)
        chunk_q = self._db.query(KnowledgeChunk)
        if self._tenant_id is None:
            doc_q = doc_q.filter(KnowledgeDocument.tenant_id.is_(None))
            chunk_q = chunk_q.filter(KnowledgeChunk.tenant_id.is_(None))
        else:
            doc_q = doc_q.filter(KnowledgeDocument.tenant_id == self._tenant_id)
            chunk_q = chunk_q.filter(KnowledgeChunk.tenant_id == self._tenant_id)

        docs = {d.id: d.filename for d in doc_q.all()}
        chunks = chunk_q.order_by(KnowledgeChunk.created_at.desc()).limit(600).all()
        ranked = rank_chunks_bm25(
            query,
            [(ch, ch.content) for ch in chunks],
            top_k=top_k,
        )
        query_base = (query.split()[0] if query else "").split("/")[0].split(".")[0].lower()
        top_hits = []
        for ch, sc in ranked:
            txt_low = (ch.content or "").lower()
            has_direct_match = bool(query_base and len(query_base) >= 2 and query_base in txt_low)
            # Filter out weak unrelated reflections so e.g. A-share notes never pollute crypto analyses
            if sc < 1.35 and not has_direct_match:
                continue
            top_hits.append(
                {
                    "filename": docs.get(ch.document_id, "knowledge_doc"),
                    "relevance": round(sc, 3),
                    "excerpt": ch.content[:360],
                }
            )
        summary = (
            f"RAG v2(BM25) 命中 {len(top_hits)} 条高相关私有知识（来源：{', '.join({h['filename'] for h in top_hits})}）"
            if top_hits
            else "RAG 知识库暂无与当前标的强相关的私有文档"
        )
        return {"query": query, "retrieval_engine": "bm25_cjk_hybrid", "results": top_hits}, summary

    async def _tool_recall_past_decisions(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from app.models.research_v2 import ResearchReport as ResearchReportModel

        symbol = str(args.get("symbol") or "").strip().upper()
        limit = max(1, min(int(args.get("limit") or 4), 8))
        base = symbol.split("/")[0].split(".")[0]
        rows = (
            self._db.query(ResearchReportModel)
            .filter(ResearchReportModel.symbol.ilike(f"%{base}%"))
            .order_by(ResearchReportModel.created_at.desc())
            .limit(limit)
            .all()
        )
        memories = [
            {
                "date": r.created_at.strftime("%Y-%m-%d") if r.created_at else "",
                "symbol": r.symbol,
                "rating": r.rating,
                "direction": r.direction,
                "confidence": round(float(r.confidence or 0.0), 2),
                "summary": (r.summary or "")[:180],
                "risk_warning": (r.risk_warning or "")[:140],
            }
            for r in rows
        ]
        summary = (
            f"召回 {len(memories)} 条历史投研决策记忆（最近一次 {memories[0]['date']} 给出 {memories[0]['rating']}）"
            if memories
            else f"暂无 {symbol} 的历史投研决策记忆（首次建档）"
        )
        return {"symbol": symbol, "past_decisions": memories}, summary

    async def _tool_scan_industry_candidates(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import asyncio
        from app.services.sector_catalog import SECTOR_CATALOG, get_sector_meta
        from app.services.equity_market_data import is_equity_symbol

        raw_q = str(args.get("query") or "").strip()
        market = str(args.get("market") or "all").strip().lower()
        limit = max(3, min(int(args.get("limit") or 6), 8))

        # 1. Resolve matching sector from SECTOR_CATALOG by ID or Chinese/English keywords
        matched_sector: dict[str, Any] | None = None
        if raw_q.upper().startswith("SECTOR:"):
            matched_sector = get_sector_meta(raw_q)

        q_low = raw_q.lower()
        if matched_sector is None:
            best_score = 0
            for sec in SECTOR_CATALOG:
                if market not in ("all", "macro") and sec.get("market_id") != market:
                    continue
                score = 0
                for kw in [sec.get("name", ""), sec.get("short_name", ""), sec.get("description", ""), *(sec.get("keywords") or [])]:
                    k = str(kw).lower().strip()
                    if k and len(k) >= 2 and (k in q_low or any(seg in k for seg in q_low.split() if len(seg) >= 2)):
                        score += 2
                if score > best_score:
                    best_score = score
                    matched_sector = sec

        # Fallback: first sector for that market
        if matched_sector is None:
            for sec in SECTOR_CATALOG:
                if market in ("all", "macro") or sec.get("market_id") == market:
                    matched_sector = sec
                    break

        sector_name = str((matched_sector or {}).get("name") or raw_q or "热门产业")
        tickers = list((matched_sector or {}).get("tickers") or [])[:limit]

        async def _probe_one(sym: str) -> dict[str, Any] | None:
            try:
                if is_equity_symbol(sym):
                    meta = await self._fetch_equity_fundamentals(sym)
                    if meta and meta.get("live_price") is not None:
                        return {
                            "symbol": sym,
                            "name": meta.get("name") or sym,
                            "industry": meta.get("industry") or sector_name,
                            "price": meta.get("live_price"),
                            "daily_change_pct": meta.get("daily_change_pct"),
                            "pe_ttm": meta.get("pe_ttm") or meta.get("pe_dynamic"),
                            "pb": meta.get("pb"),
                            "roe_pct": meta.get("roe_pct"),
                            "market_cap_yi": meta.get("market_cap_yi"),
                            "net_profit_yoy_pct": meta.get("net_profit_yoy_pct"),
                            "turnover_rate_pct": meta.get("turnover_rate_pct"),
                        }
                rows = await self._fetch_klines_cached(sym, "1d")
                if rows and len(rows) >= 2:
                    closes, _, _, _ = self._extract_ohlcv(rows)
                    last_c = float(closes.iloc[-1])
                    ret20 = float((closes.iloc[-1] / closes.iloc[-min(21, len(closes))] - 1.0) * 100.0)
                    ret1 = float((closes.iloc[-1] / closes.iloc[-2] - 1.0) * 100.0)
                    return {
                        "symbol": sym,
                        "name": sym,
                        "industry": sector_name,
                        "price": round(last_c, 4 if last_c < 1 else 2),
                        "daily_change_pct": round(ret1, 2),
                        "ret_20_pct": round(ret20, 2),
                    }
            except Exception:
                return None
            return None

        probed = [x for x in await asyncio.gather(*(_probe_one(s) for s in tickers)) if x]
        top_names = "、".join(
            f"{c['name']}({c['symbol']}, 价{c['price']}, PE={c.get('pe_ttm') or '-'}, 市值{c.get('market_cap_yi') or '-'}亿)"
            for c in probed[:4]
        )
        summary = (
            f"产业「{sector_name}」横向扫描 {len(probed)} 家代表公司/标的：{top_names}"
            if probed
            else f"产业「{sector_name}」暂未拉取到实时成分标的快照"
        )
        return {
            "sector": sector_name,
            "market": market,
            "candidates": probed,
        }, summary

    async def _tool_scan_market_leaderboard(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import asyncio
        from app.domain.manipulation import ManipulationCaseRecord
        from app.models.scanner import MarketScannerHit
        from app.services.equity_market_data import fetch_eastmoney_active_board

        market = str(args.get("market") or "a_share").strip().lower()
        board_type = str(args.get("board_type") or "active").strip().lower()
        limit = max(4, min(int(args.get("limit") or 8), 12))

        board_rows: list[dict[str, Any]] = []
        if market in ("a_share", "hk_stock", "us_stock", "all"):
            try:
                raw_board = await asyncio.to_thread(fetch_eastmoney_active_board, market, limit=25)
                if board_type == "momentum":
                    raw_board.sort(key=lambda x: float(x.get("change_24h_pct") or 0.0), reverse=True)
                for row in raw_board[:limit]:
                    board_rows.append({
                        "symbol": row["symbol"],
                        "market": row["market_id"],
                        "sector": row.get("sector_name") or "",
                        "price": row["price"],
                        "change_pct": round(float(row.get("change_24h_pct") or 0.0), 2),
                        "turnover": row.get("quote_volume_24h"),
                        "volume_ratio": row.get("volume_ratio"),
                    })
            except Exception as exc:
                logger.debug("Eastmoney active board scan skipped: %s", exc)

        # Also query AlphaLoop MarketScannerHit & ManipulationCaseRecord to highlight momentum + trap warnings
        hits_q = self._db.query(MarketScannerHit)
        if self._tenant_id is None:
            hits_q = hits_q.filter(MarketScannerHit.tenant_id.is_(None))
        else:
            hits_q = hits_q.filter(MarketScannerHit.tenant_id == self._tenant_id)
        if market not in ("all", "macro"):
            hits_q = hits_q.filter(MarketScannerHit.market_id == market)
        scanner_hits = [
            {
                "symbol": h.symbol,
                "preset": h.preset_id,
                "direction": h.direction,
                "score": round(float(h.score or 0.0), 2),
                "volume_ratio": round(float(h.volume_ratio or 1.0), 2),
            }
            for h in hits_q.order_by(MarketScannerHit.detected_at.desc()).limit(limit).all()
        ]

        trap_q = self._db.query(ManipulationCaseRecord)
        if self._tenant_id is None:
            trap_q = trap_q.filter(ManipulationCaseRecord.tenant_id.is_(None))
        else:
            trap_q = trap_q.filter(ManipulationCaseRecord.tenant_id == self._tenant_id)
        trap_symbols = [
            {"symbol": r.symbol, "type": r.manipulation_type, "stage": r.lifecycle_stage}
            for r in trap_q.order_by(ManipulationCaseRecord.updated_at.desc()).limit(10).all()
        ]

        # Enrich top equity board items with Chinese names & valuation
        if board_rows and market in ("a_share", "hk_stock", "all"):
            metas = await asyncio.gather(*(self._fetch_equity_fundamentals(r["symbol"]) for r in board_rows[:5]))
            for row, meta in zip(board_rows[:5], metas):
                if meta:
                    row["name"] = meta.get("name") or row["symbol"]
                    row["industry"] = meta.get("industry") or row.get("sector")
                    row["pe_ttm"] = meta.get("pe_ttm") or meta.get("pe_dynamic")
                    row["market_cap_yi"] = meta.get("market_cap_yi")

        top_str = "、".join(
            f"{r.get('name') or r['symbol']}({r['symbol']} {r['change_pct']:+.2f}%)"
            for r in board_rows[:4]
        ) or "、".join(f"{h['symbol']}(扫描分{h['score']})" for h in scanner_hits[:4])
        summary = (
            f"榜单扫描({market}/{board_type}) 捕获 {len(board_rows)} 只活跃榜标的 + {len(scanner_hits)} 条扫描异动 + {len(trap_symbols)} 条雷达陷阱预警；头部：{top_str or '暂无'}"
        )
        return {
            "market": market,
            "board_type": board_type,
            "leaderboard": board_rows,
            "scanner_hits": scanner_hits,
            "manipulation_traps": trap_symbols,
        }, summary

    async def _tool_get_crypto_derivatives_and_dex(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Fetch live crypto CEX perpetual metrics (funding/OI) and/or DexScreener on-chain pool telemetry."""
        import asyncio
        import urllib.parse
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "BTC/USDT").strip().upper()
        base = symbol.split("/", 1)[0].replace("USDT", "").replace("USDC", "").strip() or symbol
        pair_bn = f"{base}USDT"
        meta = args.get("asset_meta") if isinstance(args.get("asset_meta"), dict) else {}
        chain_id = str(meta.get("chain_id") or "").strip().lower()
        pair_addr = str(meta.get("pair_address") or "").strip()

        timeout = aiohttp.ClientTimeout(total=6)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}

        async def _fetch_perp(session: aiohttp.ClientSession) -> dict[str, Any]:
            out: dict[str, Any] = {}
            try:
                async with session.get(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={pair_bn}", headers=headers) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        mark = float(d.get("markPrice") or 0)
                        idx = float(d.get("indexPrice") or 0)
                        fr = float(d.get("lastFundingRate") or 0) * 100.0
                        basis_bps = ((mark - idx) / idx * 10000.0) if idx > 0 else 0.0
                        out["mark_price"] = round(mark, 6 if mark < 1 else 2)
                        out["funding_rate_pct"] = round(fr, 4)
                        out["basis_bps"] = round(basis_bps, 2)
            except Exception:
                pass
            try:
                async with session.get(f"https://fapi.binance.com/fapi/v1/openInterest?symbol={pair_bn}", headers=headers) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        oi = float(d.get("openInterest") or 0)
                        out["open_interest_qty"] = round(oi, 2)
                        if out.get("mark_price"):
                            out["open_interest_usd"] = round(oi * float(out["mark_price"]), 2)
            except Exception:
                pass
            return out

        async def _fetch_dex(session: aiohttp.ClientSession, ref_price: float | None = None) -> dict[str, Any]:
            try:
                if chain_id and pair_addr:
                    url = f"https://api.dexscreener.com/latest/dex/pairs/{urllib.parse.quote(chain_id)}/{urllib.parse.quote(pair_addr)}"
                else:
                    url = f"https://api.dexscreener.com/latest/dex/search?q={urllib.parse.quote(base)}"
                async with session.get(url, headers=headers) as r:
                    if r.status != 200:
                        return {}
                    d = await r.json(content_type=None)
                pairs = d.get("pairs") or ([d.get("pair")] if d.get("pair") else [])
                if not pairs:
                    return {}
                chosen = pairs[0]
                if not (chain_id and pair_addr):
                    # Filter out anomalous/clone pools (e.g. fake $500M liquidity with $100k volume or >15% off-market price)
                    def _is_healthy_pool(p: dict[str, Any]) -> bool:
                        liq = float(((p.get("liquidity") or {}).get("usd") or 0))
                        vol24 = float(((p.get("volume") or {}).get("h24") or 0))
                        px = float(p.get("priceUsd") or 0)
                        if liq > 0 and vol24 > 0 and (liq / max(vol24, 1.0)) > 80.0 and vol24 < 500_000:
                            return False
                        if ref_price and ref_price > 0 and px > 0:
                            if abs(px - ref_price) / ref_price > 0.15:
                                return False
                        return True

                    healthy = [p for p in pairs if _is_healthy_pool(p)]
                    pool_list = healthy or pairs

                    def _rk(p: dict[str, Any]) -> tuple[int, float, float]:
                        bs = str(((p.get("baseToken") or {}).get("symbol") or "")).upper()
                        vol24 = float(((p.get("volume") or {}).get("h24") or 0))
                        liq = float(((p.get("liquidity") or {}).get("usd") or 0))
                        return (1 if bs == base else 0, vol24, liq)

                    chosen = sorted(pool_list, key=_rk, reverse=True)[0]
                bt = chosen.get("baseToken") or {}
                tx24 = ((chosen.get("txns") or {}).get("h24") or {})
                vol = chosen.get("volume") or {}
                chg = chosen.get("priceChange") or {}
                liq = float(((chosen.get("liquidity") or {}).get("usd") or 0))
                fdv = float(chosen.get("fdv") or 0)
                vol24 = float(vol.get("h24") or 0)
                return {
                    "token_name": bt.get("name") or base,
                    "token_symbol": bt.get("symbol") or base,
                    "chain_id": chosen.get("chainId") or chain_id,
                    "dex_id": chosen.get("dexId") or "",
                    "pair_address": chosen.get("pairAddress") or pair_addr,
                    "price_usd": float(chosen.get("priceUsd") or 0),
                    "change_1h_pct": float(chg.get("h1") or 0),
                    "change_6h_pct": float(chg.get("h6") or 0),
                    "change_24h_pct": float(chg.get("h24") or 0),
                    "liquidity_usd": round(liq, 2),
                    "fdv_usd": round(fdv, 2),
                    "volume_24h_usd": round(vol24, 2),
                    "vol_to_liq_ratio": round(vol24 / liq, 2) if liq > 0 else None,
                    "liq_to_fdv_pct": round(liq / fdv * 100.0, 2) if fdv > 0 else None,
                    "buys_24h": int(tx24.get("buys") or 0),
                    "sells_24h": int(tx24.get("sells") or 0),
                }
            except Exception:
                return {}

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            perp_data = await _fetch_perp(session)
            ref_px = float(perp_data["mark_price"]) if perp_data.get("mark_price") else None
            dex_data = await _fetch_dex(session, ref_price=ref_px)

        parts: list[str] = []
        if perp_data:
            oi_m = f"${perp_data['open_interest_usd'] / 1e6:.1f}M" if perp_data.get("open_interest_usd") else "-"
            parts.append(
                f"Binance永续 资金费率={perp_data.get('funding_rate_pct', 0):+.4f}% / 基差={perp_data.get('basis_bps', 0):+.1f}bps / OI={oi_m}"
            )
        if dex_data:
            parts.append(
                f"链上DEX({dex_data.get('chain_id','').upper()}/{dex_data.get('dex_id','')}) "
                f"{dex_data.get('token_name')} 现价=${dex_data.get('price_usd', 0):.6g} (24h {dex_data.get('change_24h_pct', 0):+.2f}%) "
                f"流动性=${dex_data.get('liquidity_usd', 0):,.0f} / 24h量=${dex_data.get('volume_24h_usd', 0):,.0f} "
                f"/ FDV=${dex_data.get('fdv_usd', 0):,.0f} / 买卖笔数 {dex_data.get('buys_24h', 0)}:{dex_data.get('sells_24h', 0)}"
            )
        summary = "；".join(parts) if parts else f"{symbol} 暂未检索到 Binance 永续合约或链上 DEX 实时池数据"
        return {"symbol": symbol, "perp": perp_data, "dex": dex_data}, summary

    async def _tool_get_equity_fundamentals_and_flow(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Fetch live equity valuation multiples, turnover, and official announcements (A/HK/US)."""
        import asyncio

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "a_share").strip().lower()
        fundamentals, announcements = await asyncio.gather(
            self._fetch_equity_fundamentals(symbol),
            self._fetch_equity_announcements(symbol, limit=5),
        )
        f = fundamentals or {}
        ann_titles = [a.get("title", "") for a in (announcements or [])[:3] if a.get("title")]
        parts: list[str] = []
        if f:
            parts.append(
                f"{f.get('name') or symbol}({market}) 现价={f.get('live_price')} "
                f"PE={f.get('pe_ttm') or f.get('pe_dynamic') or '-'} PB={f.get('pb') or '-'} "
                f"ROE={f.get('roe_pct') or '-'}% 市值={f.get('market_cap_yi') or '-'}亿 "
                f"换手={f.get('turnover_rate_pct') or '-'}% 净利同比={f.get('net_profit_yoy_pct') or '-'}%"
            )
        if ann_titles:
            parts.append("最新公告：" + " | ".join(ann_titles))
        summary = "；".join(parts) if parts else f"{symbol} 暂未拉取到实时股票基本面估值与公告"
        return {
            "symbol": symbol,
            "market": market,
            "fundamentals": f,
            "announcements": announcements or [],
        }, summary

    async def _tool_get_asset_profile_and_news(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Fetch real asset/project identity (CoinGecko or EastMoney) + targeted breaking news RSS."""
        import asyncio
        import re as _re
        import urllib.parse
        import xml.etree.ElementTree as ET
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "crypto").strip().lower()
        base = symbol.split("/", 1)[0].split(".", 1)[0]
        timeout = aiohttp.ClientTimeout(total=6)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json,application/xml,text/xml"}

        profile: dict[str, Any] = {}
        targeted_news: list[dict[str, str]] = []

        async def _fetch_coingecko_profile(session: aiohttp.ClientSession) -> dict[str, Any]:
            try:
                surl = f"https://api.coingecko.com/api/v3/search?query={urllib.parse.quote(base)}"
                async with session.get(surl, headers=headers) as r:
                    if r.status != 200:
                        return {}
                    sd = await r.json(content_type=None)
                coins = (sd or {}).get("coins") or []
                if not coins:
                    return {}
                exact = [c for c in coins if str(c.get("symbol") or "").upper() == base]
                picked = exact[0] if exact else coins[0]
                cid = str(picked.get("id") or "")
                out = {
                    "id": cid,
                    "name": picked.get("name") or base,
                    "symbol": str(picked.get("symbol") or base).upper(),
                    "market_cap_rank": picked.get("market_cap_rank"),
                }
                if cid:
                    durl = (
                        f"https://api.coingecko.com/api/v3/coins/{urllib.parse.quote(cid)}"
                        "?localization=false&tickers=false&community_data=false&developer_data=false&sparkline=false"
                    )
                    async with session.get(durl, headers=headers) as dr:
                        if dr.status == 200:
                            dd = await dr.json(content_type=None)
                            desc = _re.sub(r"<[^>]+>", "", str(((dd.get("description") or {}).get("en")) or "")).strip()
                            md = dd.get("market_data") or {}
                            out["categories"] = [c for c in (dd.get("categories") or []) if c][:4]
                            out["description"] = desc[:380]
                            out["market_cap_usd"] = (md.get("market_cap") or {}).get("usd")
                            out["fdv_usd"] = (md.get("fully_diluted_valuation") or {}).get("usd")
                            out["circulating_supply"] = md.get("circulating_supply")
                            out["total_supply"] = md.get("total_supply")
                            if out["circulating_supply"] and out["total_supply"]:
                                out["circulating_ratio_pct"] = round(
                                    float(out["circulating_supply"]) / float(out["total_supply"]) * 100.0, 1
                                )
                return out
            except Exception:
                return {}

        _SEO_NOISE_PATTERNS = (
            "实时汇率", "今日价格", "汇率与计算", "转换为", "兑 ", "price today", "live price",
            "price prediction", "calculator", "converter", "币价，图表", "实时行情",
        )

        def _is_seo_price_junk(title: str) -> bool:
            low = title.lower()
            return any(pat in low for pat in _SEO_NOISE_PATTERNS)

        async def _fetch_targeted_google_news(session: aiohttp.ClientSession, q_str: str, zh: bool = False) -> list[dict[str, str]]:
            try:
                params = (
                    {"q": q_str, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"}
                    if zh
                    else {"q": q_str, "hl": "en-US", "gl": "US", "ceid": "US:en"}
                )
                url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
                async with session.get(url, headers=headers) as r:
                    if r.status != 200:
                        return []
                    xml_txt = await r.text()
                root = ET.fromstring(xml_txt)
                items: list[dict[str, str]] = []
                for item in root.findall(".//item")[:14]:
                    title = (item.findtext("title") or "").strip()
                    pub = (item.findtext("pubDate") or "").strip()
                    src = (item.findtext("source") or "").strip()
                    if title and not _is_seo_price_junk(title):
                        items.append({"title": title, "published": pub[:22], "source": src})
                        if len(items) >= 5:
                            break
                return items
            except Exception:
                return []

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            if market == "crypto":
                profile = await _fetch_coingecko_profile(session)
                proj_name = str(profile.get("name") or "").strip()
                q_en = f'"{proj_name}" OR "{base}" (listing OR airdrop OR launch OR Sui OR DeFi OR Binance OR funding)' if proj_name and proj_name.upper() != base else f'{base} crypto (listing OR airdrop OR Binance OR news)'
                q_zh = f'"{proj_name}" OR {base} (上线 OR 暴涨 OR 公告 OR 融资 OR 生态)' if proj_name and proj_name.upper() != base else f'{base} (上线 OR 暴涨 OR 公告 OR 代币)'
                en_news, zh_news = await asyncio.gather(
                    _fetch_targeted_google_news(session, q_en, zh=False),
                    _fetch_targeted_google_news(session, q_zh, zh=True),
                )
                targeted_news = (zh_news[:3] + en_news[:4])[:6]
            else:
                fund = await self._fetch_equity_fundamentals(symbol)
                name = str((fund or {}).get("name") or base)
                profile = {
                    "name": name,
                    "symbol": symbol,
                    "industry": (fund or {}).get("industry") or "",
                    "market_cap_yi": (fund or {}).get("market_cap_yi"),
                    "pe_ttm": (fund or {}).get("pe_ttm") or (fund or {}).get("pe_dynamic"),
                    "roe_pct": (fund or {}).get("roe_pct"),
                }
                q_news = f"{name} {base}" if market in ("a_share", "hk_stock") else f"{base} stock earnings"
                targeted_news = await _fetch_targeted_google_news(
                    session, q_news, zh=market in ("a_share", "hk_stock")
                )

        parts: list[str] = []
        if profile:
            if market == "crypto":
                cats = "/".join(profile.get("categories") or [])
                circ = f"流通率={profile['circulating_ratio_pct']}%" if profile.get("circulating_ratio_pct") else ""
                mcap = f"市值=${float(profile['market_cap_usd']) / 1e6:.1f}M" if profile.get("market_cap_usd") else ""
                desc_short = (profile.get("description") or "")[:140]
                parts.append(
                    f"项目档案：{profile.get('name', base)}({profile.get('symbol', base)}) "
                    f"{('赛道=' + cats + ' ') if cats else ''}{mcap} {circ} {desc_short}".strip()
                )
            else:
                parts.append(
                    f"公司档案：{profile.get('name', symbol)} 行业={profile.get('industry') or '-'} "
                    f"市值={profile.get('market_cap_yi') or '-'}亿 PE={profile.get('pe_ttm') or '-'}"
                )
        if targeted_news:
            parts.append(
                f"定向检索到 {len(targeted_news)} 条标的相关资讯："
                + " | ".join(n["title"][:60] for n in targeted_news[:3])
            )
        summary = "；".join(parts) if parts else f"暂未检索到 {symbol} 的项目百科与定向新闻"
        return {
            "symbol": symbol,
            "market": market,
            "profile": profile,
            "targeted_news": targeted_news,
        }, summary

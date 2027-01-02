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


def _opt_float(value: Any) -> float | None:
    """A number the upstream feed actually published, or None when it published nothing.

    Coercing a missing field to 0.0 turns "not published" into "measured at zero", which the
    research agent would then report as a fact.
    """
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _opt_int(value: Any) -> int | None:
    number = _opt_float(value)
    return int(number) if number is not None else None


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
    "get_financial_statements": {
        "name": "get_financial_statements",
        "description": (
            "Fetch real multi-quarter financial statements (revenue, YoY/QoQ growth, net profit, deducted "
            "net profit, gross/net margin, ROE, operating cash flow per share, debt ratio) plus business-line "
            "revenue & gross-margin breakdown for A-share, HK, and US equities."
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
    "get_brokerage_consensus": {
        "name": "get_brokerage_consensus",
        "description": (
            "Fetch latest institutional sell-side brokerage research reports, analyst ratings, and 2-year "
            "EPS/PE consensus earnings forecasts (company-specific or industry-wide)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "a_share"},
                "industry_query": {"type": "string", "default": ""},
            },
            "required": ["symbol"],
        },
    },
    "fetch_company_official_site": {
        "name": "fetch_company_official_site",
        "description": (
            "Auto-discover a company or crypto protocol's official website / newsroom / IR URL and extract "
            "recent product launches, order partnerships, factory/capacity milestones, and official updates."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "a_share"},
                "url": {"type": "string", "default": ""},
            },
            "required": ["symbol"],
        },
    },
    "web_investigate_search": {
        "name": "web_investigate_search",
        "description": (
            "Execute autonomous multi-angle open-web investigative searches (orders, factory expansion, "
            "sales channels, supply-chain pricing, OR move root-cause attribution) across configured search "
            "providers (Tavily/Bocha/Brave) and built-in EastMoney Financial Search + Google News RSS."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "market": {"type": "string", "default": "a_share"},
                "queries": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["queries"],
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
        if tool_name.startswith("mcp:"):
            data, summary = await self._execute_external_mcp(tool_name, arguments or {})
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

    async def _execute_external_mcp(self, full_name: str, context_args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Invoke an external MCP server tool (`mcp:<server_name>:<tool_name>`) and map research context args."""
        from app.models.research_extensions import ExternalMcpServer
        from app.services.mcp_client import ExternalMcpClient
        from app.services.providers.crypto import ProviderSecretCodec

        parts = full_name.split(":", 2)
        if len(parts) != 3:
            return {"status": "error", "error": "invalid mcp tool format"}, f"{full_name} 格式无效"
        _, server_name, remote_tool = parts

        q = self._db.query(ExternalMcpServer).filter(
            ExternalMcpServer.name == server_name,
            ExternalMcpServer.enabled.is_(True),
        )
        if self._tenant_id is not None:
            q = q.filter((ExternalMcpServer.tenant_id == self._tenant_id) | (ExternalMcpServer.tenant_id.is_(None)))
        srv = q.first()
        if srv is None:
            return {"status": "error", "error": "server not found or disabled"}, f"外部 MCP {server_name} 未启用"

        # Adapt arguments to the remote tool's JSON Schema properties
        tool_meta = next((t for t in (srv.discovered_tools or []) if t.get("name") == remote_tool), {})
        props = ((tool_meta.get("inputSchema") or {}).get("properties")) or {}
        sym = str(context_args.get("symbol") or "").strip()
        user_q = str(context_args.get("query") or context_args.get("user_prompt") or sym).strip()
        mapped_args: dict[str, Any] = {}
        if props:
            for k in props.keys():
                kl = k.lower()
                if kl in ("query", "q", "search", "keyword", "keywords", "prompt", "topic"):
                    mapped_args[k] = user_q or sym
                elif kl in ("symbol", "ticker", "code", "stock", "asset"):
                    mapped_args[k] = sym
                elif kl in ("market", "exchange"):
                    mapped_args[k] = str(context_args.get("market") or "all")
                elif kl in ("limit", "max_results", "count", "top_k"):
                    mapped_args[k] = 5
        else:
            mapped_args = {"query": user_q or sym}

        creds = (
            ProviderSecretCodec().decrypt_dict(srv.credentials_encrypted, tenant_id=srv.tenant_id)
            if srv.credentials_encrypted
            else None
        )
        res = await ExternalMcpClient(timeout_s=10.0).call_tool(
            srv.base_url,
            tool_name=remote_tool,
            arguments=mapped_args,
            credentials=creds,
            custom_headers=srv.custom_headers or {},
        )
        if res.get("ok"):
            txt = str(res.get("text") or "").strip()
            preview = txt.splitlines()[0][:140] if txt else "已返回结构化数据"
            return (
                {"server": server_name, "tool": remote_tool, "arguments": mapped_args, "output": txt[:2000]},
                f"外部 MCP[{srv.label}/{remote_tool}] 返回：{preview}",
            )
        err = str(res.get("error") or "调用失败")[:120]
        return (
            {"server": server_name, "tool": remote_tool, "status": "error", "error": err},
            f"外部 MCP[{srv.label}/{remote_tool}] 调用异常：{err}",
        )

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

        # Compute deterministic live manipulation & historical K-line pattern score from cached klines
        live_score = 18
        drivers: list[str] = []
        kline_patterns: dict[str, Any] = {}
        cached_rows = None
        for (k_sym, _k_tf), k_rows in self._kline_cache.items():
            if k_sym == symbol or k_sym.split("/")[0] == base:
                cached_rows = k_rows
                break
        if cached_rows and len(cached_rows) >= 15:
            closes, highs, lows, vols = self._extract_ohlcv(cached_rows)
            if len(closes) >= 15:
                is_crypto = "/" in symbol
                surge_thr = 15.0 if is_crypto else 7.5
                dump_thr = -10.0 if is_crypto else -4.5
                pct_rets = closes.pct_change().fillna(0.0) * 100.0
                ret1 = float(pct_rets.iloc[-1])
                abs_ret1 = abs(ret1)
                ret5 = float((closes.iloc[-1] / closes.iloc[-min(6, len(closes))] - 1.0) * 100.0)
                avg_v = float(vols.tail(20).mean()) if len(vols) else 0.0
                vratio = float(vols.iloc[-1] / avg_v) if avg_v > 0 else 1.0
                bar_range = float(highs.iloc[-1] - lows.iloc[-1])
                upper_wick_ratio = (
                    float(highs.iloc[-1] - max(float(closes.iloc[-1]), float(closes.iloc[-2]))) / bar_range
                    if bar_range > 0
                    else 0.0
                )
                lower_wick_ratio = (
                    float(min(float(closes.iloc[-1]), float(closes.iloc[-2])) - lows.iloc[-1]) / bar_range
                    if bar_range > 0
                    else 0.0
                )
                delta = closes.diff()
                gain = delta.clip(lower=0).rolling(14).mean().iloc[-1]
                loss = (-delta.clip(upper=0)).rolling(14).mean().iloc[-1]
                rsi14 = 100.0 - (100.0 / (1.0 + gain / loss)) if loss > 0 else 50.0

                # Historical K-line manipulation pattern audit (last 90 bars)
                hist_n = min(90, len(closes) - 4)
                pump_count = 0
                pump_and_dump_count = 0
                if hist_n >= 10:
                    start_i = len(closes) - hist_n
                    for idx in range(start_i, len(closes) - 3):
                        if float(pct_rets.iloc[idx]) >= surge_thr:
                            pump_count += 1
                            fwd_min = float(
                                (closes.iloc[idx + 1 : idx + 4].min() / closes.iloc[idx] - 1.0) * 100.0
                            )
                            if fwd_min <= dump_thr:
                                pump_and_dump_count += 1

                # Recent 10-bar high-volume upper-wick distribution count
                dist_wicks_10 = 0
                for idx in range(max(1, len(closes) - 10), len(closes)):
                    br = float(highs.iloc[idx] - lows.iloc[idx])
                    if br > 0 and avg_v > 0:
                        uw = float(highs.iloc[idx] - max(float(closes.iloc[idx]), float(closes.iloc[idx - 1]))) / br
                        if uw >= 0.45 and float(vols.iloc[idx]) >= avg_v * 1.8:
                            dist_wicks_10 += 1

                # Drawdown from 20-bar high & stabilization detector
                high_20 = float(highs.tail(20).max())
                dd_from_20h = round((float(closes.iloc[-1]) / high_20 - 1.0) * 100.0, 2) if high_20 > 0 else 0.0
                ema7_now = float(closes.ewm(span=7, adjust=False).mean().iloc[-1])
                higher_low_3d = bool(len(lows) >= 4 and float(lows.iloc[-1]) >= float(lows.iloc[-3:-1].min()))
                vol_shrinking = bool(vratio < 0.78)
                reclaimed_ema7 = bool(float(closes.iloc[-1]) >= ema7_now)

                if ret5 >= (12.0 if is_crypto else 5.0):
                    stab_status = "处于拉升/脉冲期（重点评估续航与派发风险，非下跌阶段）"
                elif dd_from_20h <= (-12.0 if is_crypto else -6.0):
                    if reclaimed_ema7 and higher_low_3d:
                        stab_status = "初步止跌修复（站回EMA7且近3日低点抬高）"
                    elif vol_shrinking and (higher_low_3d or lower_wick_ratio >= 0.4):
                        stab_status = "缩量磨底观察（抛压衰减，待放量阳线确认右侧止跌）"
                    else:
                        stab_status = "尚未止跌（仍处均线下方，跌势未出现缩量企稳或反包确认）"
                else:
                    stab_status = "区间震荡整理（无极端拉砸或单边恐慌）"

                kline_patterns = {
                    "historical_pump_bars_90d": pump_count,
                    "historical_pump_and_dump_cycles_90d": pump_and_dump_count,
                    "upper_wick_distribution_bars_10d": dist_wicks_10,
                    "drawdown_from_20d_high_pct": dd_from_20h,
                    "stabilization_status": stab_status,
                    "higher_low_3d": higher_low_3d,
                    "vol_shrinking": vol_shrinking,
                    "reclaimed_ema7": reclaimed_ema7,
                }

                if abs_ret1 >= 30:
                    live_score += 28
                    drivers.append(f"单日异动幅度 {abs_ret1:.1f}%（极端脉冲）")
                elif abs_ret1 >= 12:
                    live_score += 14
                    drivers.append(f"单日波动幅度 {abs_ret1:.1f}%")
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
                if pump_and_dump_count >= 2:
                    live_score += 10
                    drivers.append(f"近90期出现 {pump_and_dump_count}/{pump_count} 次脉冲后3日回撤拉砸前科")
                elif pump_count >= 1:
                    drivers.append(f"近90期脉冲 {pump_count} 次（拉砸回撤 {pump_and_dump_count} 次）")
                if dist_wicks_10 >= 2:
                    live_score += 8
                    drivers.append(f"近10期出现 {dist_wicks_10} 根放量长上影派发 K 线")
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
        stab_note = f"；止跌/阶段状态：{kline_patterns['stabilization_status']}" if kline_patterns.get("stabilization_status") else ""
        summary = f"反操纵雷达实时评分 {live_score}/100（阶段：{stage_cn}；历史入库案例 0 条）：{driver_txt}{stab_note}"
        return {
            "symbol": symbol,
            "risk_score": live_score,
            "live_stage": live_stage,
            "stage_label": stage_cn,
            "cases": [],
            "drivers": drivers,
            "kline_patterns": kline_patterns,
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
                "volume_ratio_est": float(h.volume_ratio or 1.0),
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
            "（volume_ratio_est 为涨跌幅/振幅推算的估算值，非实测成交量比）"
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
        # Expand query with real company industry if user named a specific company (e.g. "分析宁德时代" -> "电池 新能源")
        inferred_industry = ""
        inferred_sym = ""
        try:
            from app.services.research.symbol_resolver import resolve_symbol_and_market

            rsym, rmkt = await resolve_symbol_and_market(raw_q, explicit_market=None if market == "all" else market)
            if rsym and not rsym.startswith(("SECTOR:", "BOARD:", "INDUSTRY:", "MACRO")):
                inferred_sym = rsym
                if is_equity_symbol(rsym):
                    emeta = await self._fetch_equity_fundamentals(rsym)
                    inferred_industry = str((emeta or {}).get("industry") or "").strip()
                    if market == "all" and rmkt in ("a_share", "hk_stock", "us_stock"):
                        market = rmkt
        except Exception:
            pass

        enriched_q = f"{q_low} {inferred_industry.lower()}".strip()
        # Extra high-signal Chinese industry alias map to prevent bad fallbacks
        _EXTRA_INDUSTRY_MAP: list[tuple[tuple[str, ...], str, list[str]]] = [
            (("电池", "宁德", "锂电", "储能", "新能源", "光伏", "风电", "比亚迪", "逆变器"), "新能源与动力储能电池", ["300750.SZ", "002594.SZ", "300014.SZ", "300274.SZ", "601012.SH", "002460.SZ"]),
            (("半导体", "芯片", "光刻", "算力", "gpu", "中芯", "寒武纪", "英伟达"), "半导体与 AI 算力产业链", ["688981.SH", "002371.SZ", "688256.SH", "603986.SH", "300308.SZ", "NVDA"]),
            (("汽车", "智驾", "自动驾驶", "机器人", "人形", "赛力斯", "小米"), "智能汽车与人形机器人", ["002594.SZ", "601127.SH", "002050.SZ", "688017.SH", "01810.HK", "TSLA"]),
            (("消费", "白酒", "茅台", "家电", "美的", "伊利"), "大消费与品牌龙头", ["600519.SH", "000858.SZ", "000333.SZ", "600887.SH", "000651.SZ"]),
            (("医药", "创新药", "医疗", "恒瑞", "迈瑞", "药明"), "创新药与高端医疗器械", ["600276.SH", "300760.SZ", "603259.SH", "688271.SH", "06160.HK"]),
            (("互联网", "科技", "腾讯", "阿里", "美团", "游戏", "大模型"), "中国科技与互联网平台", ["00700.HK", "09988.HK", "03690.HK", "01810.HK", "09888.HK"]),
        ]

        custom_sector_name = ""
        custom_tickers: list[str] = []
        if matched_sector is None:
            for kws, sname, sticks in _EXTRA_INDUSTRY_MAP:
                if any(k in enriched_q for k in kws):
                    custom_sector_name = sname
                    custom_tickers = list(sticks)
                    if inferred_sym and inferred_sym not in custom_tickers:
                        custom_tickers.insert(0, inferred_sym)
                    break

        if matched_sector is None and not custom_tickers:
            best_score = 0
            for sec in SECTOR_CATALOG:
                if market not in ("all", "macro") and sec.get("market_id") != market:
                    continue
                score = 0
                for kw in [sec.get("name", ""), sec.get("short_name", ""), sec.get("description", ""), *(sec.get("keywords") or [])]:
                    k = str(kw).lower().strip()
                    if k and len(k) >= 2 and (k in enriched_q or any(seg in k for seg in enriched_q.split() if len(seg) >= 2)):
                        score += 2
                if score > best_score:
                    best_score = score
                    matched_sector = sec

        # Safe fallback: if query contains Chinese and no crypto keywords, prefer A-share sector instead of Crypto DePIN
        if matched_sector is None and not custom_tickers:
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in raw_q)
            wants_crypto = any(k in q_low for k in ("crypto", "币", "链", "defi", "btc", "eth", "sol", "web3", "depin"))
            for sec in SECTOR_CATALOG:
                if has_cjk and not wants_crypto and sec.get("market_id") == "crypto":
                    continue
                if market in ("all", "macro") or sec.get("market_id") == market:
                    matched_sector = sec
                    break

        sector_name = custom_sector_name or str((matched_sector or {}).get("name") or raw_q or "热门产业")
        tickers = (custom_tickers or list((matched_sector or {}).get("tickers") or []))[:limit]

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
                        "volume_ratio_est": row.get("volume_ratio"),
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
                "volume_ratio_est": round(float(h.volume_ratio or 1.0), 2),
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
            "（volume_ratio_est 为涨跌幅/振幅推算的估算值，非实测成交量比）"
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
                        mark = _opt_float(d.get("markPrice"))
                        idx = _opt_float(d.get("indexPrice"))
                        fr = _opt_float(d.get("lastFundingRate"))
                        if mark is not None:
                            out["mark_price"] = round(mark, 6 if mark < 1 else 2)
                        if fr is not None:
                            out["funding_rate_pct"] = round(fr * 100.0, 4)
                        # A missing index price has no basis; 0.0 would report "no premium".
                        if mark is not None and idx is not None and idx > 0:
                            out["basis_bps"] = round((mark - idx) / idx * 10000.0, 2)
            except Exception:
                pass
            try:
                async with session.get(f"https://fapi.binance.com/fapi/v1/openInterest?symbol={pair_bn}", headers=headers) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        oi = _opt_float(d.get("openInterest"))
                        if oi is not None:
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
                liq = _opt_float((chosen.get("liquidity") or {}).get("usd"))
                fdv = _opt_float(chosen.get("fdv"))
                vol24 = _opt_float(vol.get("h24"))
                return {
                    "token_name": bt.get("name") or base,
                    "token_symbol": bt.get("symbol") or base,
                    "chain_id": chosen.get("chainId") or chain_id,
                    "dex_id": chosen.get("dexId") or "",
                    "pair_address": chosen.get("pairAddress") or pair_addr,
                    # A field the pool does not publish stays None: the research agent must never
                    # read a fabricated $0 price or a fabricated 0.00% move as a measurement.
                    "price_usd": _opt_float(chosen.get("priceUsd")),
                    "change_1h_pct": _opt_float(chg.get("h1")),
                    "change_6h_pct": _opt_float(chg.get("h6")),
                    "change_24h_pct": _opt_float(chg.get("h24")),
                    "liquidity_usd": round(liq, 2) if liq is not None else None,
                    "fdv_usd": round(fdv, 2) if fdv is not None else None,
                    "volume_24h_usd": round(vol24, 2) if vol24 is not None else None,
                    "vol_to_liq_ratio": round(vol24 / liq, 2) if vol24 is not None and liq else None,
                    "liq_to_fdv_pct": round(liq / fdv * 100.0, 2) if liq is not None and fdv else None,
                    "buys_24h": _opt_int(tx24.get("buys")),
                    "sells_24h": _opt_int(tx24.get("sells")),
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
            fr_pct = perp_data.get("funding_rate_pct")
            basis = perp_data.get("basis_bps")
            parts.append(
                "Binance永续 "
                f"资金费率={f'{fr_pct:+.4f}%' if fr_pct is not None else '-'} / "
                f"基差={f'{basis:+.1f}bps' if basis is not None else '-'} / OI={oi_m}"
            )
        if dex_data:
            px = dex_data.get("price_usd")
            c24 = dex_data.get("change_24h_pct")
            liq_usd = dex_data.get("liquidity_usd")
            vol_usd = dex_data.get("volume_24h_usd")
            fdv_usd = dex_data.get("fdv_usd")
            buys = dex_data.get("buys_24h")
            sells = dex_data.get("sells_24h")
            parts.append(
                f"链上DEX({dex_data.get('chain_id','').upper()}/{dex_data.get('dex_id','')}) "
                f"{dex_data.get('token_name')} 现价={f'${px:.6g}' if px is not None else '-'} "
                f"(24h {f'{c24:+.2f}%' if c24 is not None else '-'}) "
                f"流动性={f'${liq_usd:,.0f}' if liq_usd is not None else '-'} / "
                f"24h量={f'${vol_usd:,.0f}' if vol_usd is not None else '-'} / "
                f"FDV={f'${fdv_usd:,.0f}' if fdv_usd is not None else '-'} / "
                f"买卖笔数 {buys if buys is not None else '-'}:{sells if sells is not None else '-'}"
            )
        summary = "；".join(parts) if parts else f"{symbol} 暂未检索到 Binance 永续合约或链上 DEX 实时池数据"
        return {"symbol": symbol, "perp": perp_data, "dex": dex_data}, summary

    async def _fetch_equity_announcements(self, symbol: str, limit: int = 6) -> list[dict[str, str]]:
        """Fetch latest official exchange announcements for A-share tickers (EastMoney CNINFO mirror)."""
        import aiohttp
        from app.services.system_trust import client_ssl_context

        base_token = symbol.strip().upper().split("/")[0].split(".")[0]
        if not (base_token.isdigit() and len(base_token) == 6):
            return []
        url = (
            "https://np-anotice-stock.eastmoney.com/api/security/ann"
            f"?page_size={max(1, min(limit, 12))}&page_index=1&ann_type=A&client_source=web"
            f"&stock_list={base_token}&f_node=0&s_node=0"
        )
        try:
            timeout = aiohttp.ClientTimeout(total=6)
            connector = aiohttp.TCPConnector(ssl=client_ssl_context())
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.get(url, headers={"User-Agent": "Mozilla/5.0 AlphaLoop/2.5"}) as resp:
                    if resp.status != 200:
                        return []
                    payload = await resp.json(content_type=None)
            out: list[dict[str, str]] = []
            for row in ((payload or {}).get("data") or {}).get("list") or []:
                title = str(row.get("title") or "").strip()
                if not title:
                    continue
                cols = row.get("columns") or []
                col_name = str(cols[0].get("column_name") or "") if cols and isinstance(cols[0], dict) else ""
                out.append({
                    "title": title[:160],
                    "notice_date": str(row.get("notice_date") or row.get("display_time") or "")[:19],
                    "category": col_name,
                    "art_code": str(row.get("art_code") or ""),
                })
            return out
        except Exception as exc:
            logger.debug("_fetch_equity_announcements skipped for %s: %s", symbol, exc)
            return []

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

    @staticmethod
    def _em_secucode(symbol: str, market: str) -> tuple[str, str]:
        """Return (dot_code e.g. '300750.SZ', prefix_code e.g. 'SZ300750') for EastMoney F10 endpoints."""
        s = symbol.strip().upper()
        base = s.split("/")[0].split(".")[0]
        if market == "a_share" or (base.isdigit() and len(base) == 6):
            if s.endswith(".SH") or base.startswith(("6", "9")):
                return f"{base}.SH", f"SH{base}"
            if s.endswith(".BJ") or base.startswith(("4", "8")):
                return f"{base}.BJ", f"BJ{base}"
            return f"{base}.SZ", f"SZ{base}"
        if market == "hk_stock" or s.endswith(".HK"):
            padded = base.zfill(5) if base.isdigit() else base
            return f"{padded}.HK", f"HK{padded}"
        return f"{base}.O", base

    async def _tool_get_financial_statements(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Fetch real multi-quarter financial statements + business breakdown for A/HK/US equities."""
        import asyncio
        import urllib.parse
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "a_share").strip().lower()
        base = symbol.split("/")[0].split(".")[0]
        if market == "crypto" or "/" in symbol:
            return (
                {"symbol": symbol, "market": market, "quarters": [], "segments": []},
                f"{symbol} 为加密代币，请参考链上协议/DEX与代币流通率数据（无传统上市公司季报）",
            )

        dot_code, prefix_code = self._em_secucode(symbol, market)
        timeout = aiohttp.ClientTimeout(total=10)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        hdrs = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
        }

        def _yi(val: Any) -> float | None:
            try:
                f = float(val)
                return round(f / 1e8, 2)
            except (TypeError, ValueError):
                return None

        def _pct(val: Any) -> float | None:
            try:
                return round(float(val), 2)
            except (TypeError, ValueError):
                return None

        quarters: list[dict[str, Any]] = []
        ytd_reports: list[dict[str, Any]] = []
        segments: list[dict[str, Any]] = []
        mgmt_summary = ""

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            if market == "a_share" or (base.isdigit() and len(base) == 6):
                async def _fetch_qtr() -> list[dict[str, Any]]:
                    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/ZYZBAjaxNew?type=2&code={prefix_code}"
                    try:
                        async with session.get(url, headers=hdrs) as r:
                            if r.status != 200:
                                return []
                            d = await r.json(content_type=None)
                        rows = (d or {}).get("data") or []
                        out = []
                        for row in rows[:5]:
                            rdate = str(row.get("REPORT_DATE") or "")[:10]
                            out.append({
                                "period": rdate,
                                "revenue_yi": _yi(row.get("TOTALOPERATEREVE")),
                                "rev_yoy_pct": _pct(row.get("TOTALOPERATEREVETZ")),
                                "rev_qoq_pct": _pct(row.get("YYZSRGDHBZC")),
                                "net_profit_yi": _yi(row.get("PARENTNETPROFIT")),
                                "np_yoy_pct": _pct(row.get("PARENTNETPROFITTZ")),
                                "np_qoq_pct": _pct(row.get("NETPROFITRPHBZC")),
                                "dedu_profit_yi": _yi(row.get("DEDU_PARENT_PROFIT")),
                                "dedu_yoy_pct": _pct(row.get("DPNP_YOY_RATIO")),
                                "gross_margin_pct": _pct(row.get("GROSS_PROFIT_RATIO")),
                                "net_margin_pct": _pct(row.get("NET_PROFIT_RATIO")),
                                "roe_pct": _pct(row.get("ROE_DILUTED")),
                                "ocf_per_share": _pct(row.get("PER_NETCASH")),
                                "eps": _pct(row.get("EPSJB")),
                            })
                        return out
                    except Exception:
                        return []

                async def _fetch_ytd() -> list[dict[str, Any]]:
                    cols = "REPORT_DATE_NAME,TOTALOPERATEREVE,TOTALOPERATEREVETZ,PARENTNETPROFIT,PARENTNETPROFITTZ,KCFJCXSYJLR,KCFJCXSYJLRTZ,XSMLL,XSJLL,ROEJQ,MGJYXJJE,ZCFZL,EPSJB"
                    flt = urllib.parse.quote(f'(SECUCODE="{dot_code}")')
                    url = (
                        "https://datacenter.eastmoney.com/securities/api/data/v1/get"
                        f"?reportName=RPT_F10_FINANCE_MAINFINADATA&columns={cols}&filter={flt}&pageSize=4&sortColumns=REPORT_DATE&sortTypes=-1"
                    )
                    try:
                        async with session.get(url, headers=hdrs) as r:
                            if r.status != 200:
                                return []
                            d = await r.json(content_type=None)
                        rows = ((d or {}).get("result") or {}).get("data") or []
                        return [
                            {
                                "report_name": str(row.get("REPORT_DATE_NAME") or ""),
                                "revenue_yi": _yi(row.get("TOTALOPERATEREVE")),
                                "rev_yoy_pct": _pct(row.get("TOTALOPERATEREVETZ")),
                                "net_profit_yi": _yi(row.get("PARENTNETPROFIT")),
                                "np_yoy_pct": _pct(row.get("PARENTNETPROFITTZ")),
                                "dedu_profit_yi": _yi(row.get("KCFJCXSYJLR")),
                                "dedu_yoy_pct": _pct(row.get("KCFJCXSYJLRTZ")),
                                "gross_margin_pct": _pct(row.get("XSMLL")),
                                "net_margin_pct": _pct(row.get("XSJLL")),
                                "roe_pct": _pct(row.get("ROEJQ")),
                                "ocf_per_share": _pct(row.get("MGJYXJJE")),
                                "debt_ratio_pct": _pct(row.get("ZCFZL")),
                                "eps": _pct(row.get("EPSJB")),
                            }
                            for row in rows[:4]
                        ]
                    except Exception:
                        return []

                async def _fetch_biz() -> tuple[list[dict[str, Any]], str]:
                    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/PageAjax?code={prefix_code}"
                    try:
                        async with session.get(url, headers=hdrs) as r:
                            if r.status != 200:
                                return [], ""
                            d = await r.json(content_type=None)
                        zygcfx = (d or {}).get("zygcfx") or []
                        latest_date = str(zygcfx[0].get("REPORT_DATE") or "")[:10] if zygcfx else ""
                        segs = []
                        for row in zygcfx:
                            if latest_date and str(row.get("REPORT_DATE") or "")[:10] != latest_date:
                                continue
                            mtype = str(row.get("MAINOP_TYPE") or "")
                            if mtype not in ("2", "3"):
                                continue
                            rev_yi = _yi(row.get("MAIN_BUSINESS_INCOME"))
                            ratio = _pct(float(row.get("MBI_RATIO") or 0) * 100.0) if row.get("MBI_RATIO") is not None else None
                            gm = _pct(float(row.get("GROSS_RPOFIT_RATIO") or 0) * 100.0) if row.get("GROSS_RPOFIT_RATIO") is not None else None
                            name = str(row.get("ITEM_NAME") or "").strip()
                            if name and rev_yi is not None and rev_yi > 0:
                                segs.append({
                                    "group": "分产品" if mtype == "2" else "分地区",
                                    "name": name,
                                    "revenue_yi": rev_yi,
                                    "revenue_share_pct": ratio,
                                    "gross_margin_pct": gm,
                                    "period": latest_date,
                                })
                        jyps = (d or {}).get("jyps") or []
                        mgmt = str(jyps[0].get("BUSINESS_REVIEW") or "").strip()[:360] if jyps and isinstance(jyps[0], dict) else ""
                        return segs[:8], mgmt
                    except Exception:
                        return [], ""

                quarters, ytd_reports, (segments, mgmt_summary) = await asyncio.gather(
                    _fetch_qtr(), _fetch_ytd(), _fetch_biz()
                )

            elif market == "hk_stock" or symbol.endswith(".HK"):
                flt = urllib.parse.quote(f'(SECUCODE="{dot_code}")')
                url = (
                    "https://datacenter.eastmoney.com/securities/api/data/v1/get"
                    f"?reportName=RPT_HKF10_FN_MAININDICATOR&columns=ALL&filter={flt}&pageSize=4&sortColumns=REPORT_DATE&sortTypes=-1"
                )
                try:
                    async with session.get(url, headers=hdrs) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            for row in (((d or {}).get("result") or {}).get("data") or [])[:4]:
                                ytd_reports.append({
                                    "report_name": str(row.get("REPORT_DATE_NAME") or str(row.get("REPORT_DATE") or "")[:10]),
                                    "revenue_yi": _yi(row.get("OPERATE_INCOME")),
                                    "rev_yoy_pct": _pct(row.get("OPERATE_INCOME_YOY")),
                                    "net_profit_yi": _yi(row.get("HOLDER_PROFIT")),
                                    "np_yoy_pct": _pct(row.get("HOLDER_PROFIT_YOY")),
                                    "gross_margin_pct": _pct(row.get("GROSS_PROFIT_RATIO")),
                                    "net_margin_pct": _pct(row.get("NET_PROFIT_RATIO")),
                                    "roe_pct": _pct(row.get("ROE_AVG")),
                                    "eps": _pct(row.get("BASIC_EPS")),
                                })
                except Exception:
                    pass
            else:
                for suffix in (".O", ".N"):
                    flt = urllib.parse.quote(f'(SECUCODE="{base}{suffix}")')
                    url = (
                        "https://datacenter.eastmoney.com/securities/api/data/v1/get"
                        f"?reportName=RPT_USF10_FN_GMAININDICATOR&columns=ALL&filter={flt}&pageSize=4&sortColumns=REPORT_DATE&sortTypes=-1"
                    )
                    try:
                        async with session.get(url, headers=hdrs) as r:
                            if r.status != 200:
                                continue
                            d = await r.json(content_type=None)
                            rows = ((d or {}).get("result") or {}).get("data") or []
                            if not rows:
                                continue
                            for row in rows[:4]:
                                ytd_reports.append({
                                    "report_name": str(row.get("REPORT_DATE_NAME") or str(row.get("REPORT_DATE") or "")[:10]),
                                    "revenue_yi": _yi(row.get("OPERATE_INCOME")),
                                    "rev_yoy_pct": _pct(row.get("OPERATE_INCOME_YOY")),
                                    "net_profit_yi": _yi(row.get("PARENT_HOLDER_NETPROFIT")),
                                    "np_yoy_pct": _pct(row.get("PARENT_HOLDER_NETPROFIT_YOY")),
                                    "gross_margin_pct": _pct(row.get("GROSS_PROFIT_RATIO")),
                                    "net_margin_pct": _pct(row.get("NET_PROFIT_RATIO")),
                                    "roe_pct": _pct(row.get("ROE_AVG")),
                                    "eps": _pct(row.get("BASIC_EPS")),
                                })
                            break
                    except Exception:
                        continue

        parts: list[str] = []
        if ytd_reports:
            y0 = ytd_reports[0]
            parts.append(
                f"最新累计财报({y0.get('report_name')}): 营收={y0.get('revenue_yi')}亿(同比{y0.get('rev_yoy_pct')}%), "
                f"归母净利={y0.get('net_profit_yi')}亿(同比{y0.get('np_yoy_pct')}%), "
                f"扣非净利={y0.get('dedu_profit_yi') or '-'}亿(同比{y0.get('dedu_yoy_pct') or '-'}%), "
                f"毛利率={y0.get('gross_margin_pct')}%, 净利率={y0.get('net_margin_pct')}%, "
                f"ROE={y0.get('roe_pct')}%, 每股经营现金流={y0.get('ocf_per_share') or '-'}元, 资产负债率={y0.get('debt_ratio_pct') or '-'}%"
            )
        if quarters:
            q0 = quarters[0]
            parts.append(
                f"最近单季({q0.get('period')}): 单季营收={q0.get('revenue_yi')}亿(同比{q0.get('rev_yoy_pct')}%/环比{q0.get('rev_qoq_pct')}%), "
                f"单季归母净利={q0.get('net_profit_yi')}亿(同比{q0.get('np_yoy_pct')}%/环比{q0.get('np_qoq_pct')}%), "
                f"毛利率={q0.get('gross_margin_pct')}%, 每股经营现金流={q0.get('ocf_per_share')}元（已拉取近{len(quarters)}季趋势）"
            )
        if segments:
            top_s = "、".join(
                f"{s['name']}({s.get('revenue_share_pct')}%/毛利{s.get('gross_margin_pct')}%)"
                for s in segments[:3]
            )
            parts.append(f"主营结构({segments[0].get('period')}): {top_s}")
        summary = "；".join(parts) if parts else f"{symbol} 暂未拉取到多季度财务报表"
        return {
            "symbol": symbol,
            "market": market,
            "ytd_reports": ytd_reports,
            "quarters": quarters,
            "segments": segments,
            "management_review": mgmt_summary,
        }, summary

    async def _tool_get_brokerage_consensus(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Fetch latest sell-side brokerage research reports & 2-year EPS/PE consensus forecasts."""
        import urllib.parse
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "a_share").strip().lower()
        industry_query = str(args.get("industry_query") or "").strip()
        base = symbol.split("/")[0].split(".")[0]
        is_a_code = base.isdigit() and len(base) == 6
        q_type = 0 if is_a_code and not industry_query else 1

        timeout = aiohttp.ClientTimeout(total=8)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        hdrs = {"User-Agent": "Mozilla/5.0 AlphaLoop/2.5", "Accept": "application/json"}

        params = {
            "cb": "",
            "pageNo": "1",
            "pageSize": "8",
            "industryCode": "*",
            "industry": "*",
            "rating": "",
            "ratingchange": "",
            "beginTime": "2025-06-01",
            "endTime": "2027-12-31",
            "fields": "",
            "qType": str(q_type),
        }
        if q_type == 0:
            params["code"] = base
        url = "https://reportapi.eastmoney.com/report/list?" + urllib.parse.urlencode(params)

        reports: list[dict[str, Any]] = []
        eps_this: list[float] = []
        eps_next: list[float] = []
        pe_this: list[float] = []
        pe_next: list[float] = []
        ratings: dict[str, int] = {}

        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.get(url, headers=hdrs) as r:
                    if r.status == 200:
                        payload = await r.json(content_type=None)
                        for row in ((payload or {}).get("data") or [])[:8]:
                            title = str(row.get("title") or "").strip()
                            if not title:
                                continue
                            if industry_query and q_type == 1:
                                kw = [w for w in industry_query.split() if len(w) >= 2]
                                if kw and not any(k in title or k in str(row.get("industryName") or "") for k in kw):
                                    pass
                            rat = str(row.get("emRatingName") or row.get("sRatingName") or "").strip()
                            if rat:
                                ratings[rat] = ratings.get(rat, 0) + 1
                            e1 = row.get("predictThisYearEps")
                            e2 = row.get("predictNextYearEps")
                            p1 = row.get("predictThisYearPe")
                            p2 = row.get("predictNextYearPe")
                            for arr, val in ((eps_this, e1), (eps_next, e2), (pe_this, p1), (pe_next, p2)):
                                try:
                                    fv = float(val)
                                    if fv > 0:
                                        arr.append(fv)
                                except (TypeError, ValueError):
                                    pass
                            reports.append({
                                "title": title[:120],
                                "broker": str(row.get("orgSName") or row.get("orgName") or "")[:20],
                                "date": str(row.get("publishDate") or "")[:10],
                                "rating": rat,
                                "eps_this_year": round(float(e1), 2) if e1 not in (None, "") else None,
                                "eps_next_year": round(float(e2), 2) if e2 not in (None, "") else None,
                                "pe_this_year": round(float(p1), 1) if p1 not in (None, "") else None,
                                "pe_next_year": round(float(p2), 1) if p2 not in (None, "") else None,
                            })
        except Exception as exc:
            logger.debug("Brokerage consensus fetch failed for %s: %s", symbol, exc)

        consensus: dict[str, Any] = {}
        if eps_this:
            consensus["avg_eps_this_year"] = round(sum(eps_this) / len(eps_this), 2)
        if eps_next:
            consensus["avg_eps_next_year"] = round(sum(eps_next) / len(eps_next), 2)
        if consensus.get("avg_eps_this_year") and consensus.get("avg_eps_next_year"):
            consensus["implied_eps_growth_pct"] = round(
                (consensus["avg_eps_next_year"] / consensus["avg_eps_this_year"] - 1.0) * 100.0, 1
            )
        if pe_this:
            consensus["avg_pe_this_year"] = round(sum(pe_this) / len(pe_this), 1)
        if pe_next:
            consensus["avg_pe_next_year"] = round(sum(pe_next) / len(pe_next), 1)
        consensus["ratings"] = ratings

        if reports:
            c_parts = []
            if consensus.get("avg_eps_this_year"):
                c_parts.append(
                    f"一致预期EPS 今年={consensus['avg_eps_this_year']} / 明年={consensus.get('avg_eps_next_year', '-')} "
                    f"(增速 {consensus.get('implied_eps_growth_pct', '-')}%), 前瞻PE={consensus.get('avg_pe_this_year', '-')}/{consensus.get('avg_pe_next_year', '-')}"
                )
            if ratings:
                c_parts.append("评级分布：" + "/".join(f"{k}{v}家" for k, v in ratings.items()))
            titles = " | ".join(f"[{rp['broker']} {rp['date']}] {rp['title']}" for rp in reports[:3])
            summary = f"卖方机构研报 {len(reports)} 份" + (f"（{'；'.join(c_parts)}）" if c_parts else "") + f"；最新：{titles}"
        else:
            summary = f"{symbol} 暂无最新中文卖方一致预期研报（将结合全网调研与财报自主推演）"

        return {
            "symbol": symbol,
            "market": market,
            "consensus": consensus,
            "reports": reports[:6],
        }, summary

    async def _tool_fetch_company_official_site(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Auto-discover official company/protocol website URL and fetch live newsroom/updates via Jina Reader."""
        import re as _re
        import urllib.parse
        import aiohttp
        from app.services.system_trust import client_ssl_context

        symbol = str(args.get("symbol") or "").strip().upper()
        market = str(args.get("market") or "a_share").strip().lower()
        explicit_url = str(args.get("url") or "").strip()
        base = symbol.split("/")[0].split(".")[0]

        timeout = aiohttp.ClientTimeout(total=10)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        hdrs = {"User-Agent": "AlphaLoopResearch/2.5", "Accept": "application/json,text/plain,*/*"}

        site_url = explicit_url
        org_name = ""
        main_business = ""

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            # 1. Discover official website URL automatically
            if not site_url:
                if market == "a_share" or (base.isdigit() and len(base) == 6):
                    dot_code, _ = self._em_secucode(symbol, market)
                    flt = urllib.parse.quote(f'(SECUCODE="{dot_code}")')
                    info_url = (
                        "https://datacenter.eastmoney.com/securities/api/data/v1/get"
                        f"?reportName=RPT_F10_BASIC_ORGINFO&columns=SECUCODE,ORG_NAME,ORG_WEB,MAIN_BUSINESS&filter={flt}&pageSize=1"
                    )
                    try:
                        async with session.get(info_url, headers=hdrs) as r:
                            if r.status == 200:
                                d = await r.json(content_type=None)
                                rows = ((d or {}).get("result") or {}).get("data") or []
                                if rows:
                                    org_name = str(rows[0].get("ORG_NAME") or "")
                                    main_business = str(rows[0].get("MAIN_BUSINESS") or "")[:240]
                                    raw_web = str(rows[0].get("ORG_WEB") or "").strip().split(";")[0].split(",")[0].strip()
                                    if raw_web and "." in raw_web:
                                        site_url = raw_web if raw_web.startswith("http") else f"https://{raw_web}"
                    except Exception:
                        pass
                elif market == "crypto":
                    try:
                        surl = f"https://api.coingecko.com/api/v3/search?query={urllib.parse.quote(base)}"
                        async with session.get(surl, headers=hdrs) as r:
                            if r.status == 200:
                                sd = await r.json(content_type=None)
                                coins = (sd or {}).get("coins") or []
                                exact = [c for c in coins if str(c.get("symbol") or "").upper() == base]
                                cid = str((exact[0] if exact else coins[0]).get("id") or "") if coins else ""
                                if cid:
                                    durl = f"https://api.coingecko.com/api/v3/coins/{urllib.parse.quote(cid)}?localization=false&tickers=false&market_data=false&community_data=false&developer_data=false&sparkline=false"
                                    async with session.get(durl, headers=hdrs) as dr:
                                        if dr.status == 200:
                                            dd = await dr.json(content_type=None)
                                            org_name = str(dd.get("name") or "")
                                            hps = ((dd.get("links") or {}).get("homepage")) or []
                                            for hp in hps:
                                                if hp and str(hp).startswith("http"):
                                                    site_url = str(hp).strip()
                                                    break
                    except Exception:
                        pass

            # 2. Fetch official newsroom or homepage via Jina Reader (clean Markdown)
            fetched_url = ""
            excerpt = ""
            if site_url:
                base_site = site_url.rstrip("/")
                candidates = [f"{base_site}/news/", base_site] if not site_url.endswith("/news") else [site_url]
                for cand in candidates:
                    try:
                        jurl = f"https://r.jina.ai/{cand}"
                        async with session.get(jurl, headers={"User-Agent": "AlphaLoopResearch/2.5", "X-Return-Format": "markdown"}) as r:
                            if r.status != 200:
                                continue
                            md = await r.text()
                            # Strip image tags & excessive blank lines
                            cleaned = _re.sub(r"!\[[^\]]*\]\([^)]+\)", "", md)
                            cleaned = _re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
                            lines = [ln.strip() for ln in cleaned.splitlines() if len(ln.strip()) >= 12]
                            useful = [
                                ln for ln in lines
                                if not ln.startswith(("URL Source:", "Markdown Content:", "Warning:", "http"))
                            ]
                            if useful:
                                fetched_url = cand
                                excerpt = "\n".join(useful[:22])[:1500]
                                break
                    except Exception:
                        continue

        if fetched_url and excerpt:
            first_line = excerpt.splitlines()[0][:80]
            summary = f"已直连抓取官网 {fetched_url}（{org_name or symbol}）最新动态：{first_line}（共提取 {len(excerpt)} 字官网正文）"
        elif site_url:
            summary = f"已识别官网 {site_url}（{org_name or symbol}），官网防爬限制正文提取；主营：{main_business[:100]}"
        else:
            summary = f"未自动定位到 {symbol} 的官网域名（将由全网深度搜索覆盖官方公告与新闻）"

        return {
            "symbol": symbol,
            "org_name": org_name,
            "official_url": fetched_url or site_url,
            "main_business": main_business,
            "excerpt": excerpt,
        }, summary

    async def _search_configured_web_provider(
        self,
        query: str,
        *,
        recency: str = "90d",
    ) -> list[dict[str, str]]:
        """Use ALL tenant-configured commercial search engines (Bocha 中文 + Tavily 全球 + Brave) with language routing."""
        import asyncio
        import aiohttp
        from app.services.providers.base import ProviderCategory
        from app.services.providers.config_service import ProviderConfigService
        from app.services.system_trust import client_ssl_context

        try:
            cfg_svc = ProviderConfigService()
            rows = cfg_svc.list(self._db, category=ProviderCategory.NEWS.value, tenant_id=self._tenant_id)
        except Exception:
            return []

        by_name = {
            r.provider_name: r
            for r in rows
            if r.enabled and r.provider_name in ("tavily_search", "bocha_search", "brave_search")
        }
        if not by_name:
            return []

        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in query)
        rec = (recency or "90d").strip().lower()
        bocha_freshness = (
            "oneDay" if rec in ("1d", "3d", "oneday")
            else "oneWeek" if rec in ("7d", "14d", "oneweek")
            else "oneMonth" if rec in ("30d", "onemonth")
            else "oneYear"
        )

        # Smart dual-engine selection: CJK queries prefer Bocha (plus Tavily if present); EN queries prefer Tavily + Brave
        selected_names: list[str] = []
        if has_cjk:
            for cand in ("bocha_search", "tavily_search", "brave_search"):
                if cand in by_name:
                    selected_names.append(cand)
        else:
            for cand in ("tavily_search", "brave_search", "bocha_search"):
                if cand in by_name:
                    selected_names.append(cand)
        selected_names = selected_names[:2]

        timeout = aiohttp.ClientTimeout(total=8)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())

        async def _call_one(session: aiohttp.ClientSession, pname: str) -> list[dict[str, str]]:
            row = by_name[pname]
            creds = cfg_svc.decrypt_credentials(row) or {}
            api_key = str(creds.get("api_key") or "").strip()
            if not api_key:
                return []
            try:
                if pname == "tavily_search":
                    async with session.post(
                        "https://api.tavily.com/search",
                        json={
                            "api_key": api_key,
                            "query": query,
                            "topic": "finance",
                            "search_depth": "basic",
                            "max_results": 5,
                        },
                    ) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            return [
                                {
                                    "title": str(x.get("title") or "")[:140],
                                    "snippet": str(x.get("content") or "")[:450],
                                    "url": str(x.get("url") or ""),
                                    "source": "Tavily",
                                    "published": str(x.get("published_date") or "")[:16],
                                }
                                for x in (d.get("results") or [])[:5]
                                if x.get("title")
                            ]
                elif pname == "bocha_search":
                    async with session.post(
                        "https://api.bochaai.com/v1/web-search",
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json={
                            "query": query,
                            "freshness": bocha_freshness,
                            "summary": True,
                            "count": 5,
                        },
                    ) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            if int(d.get("code") or 200) != 200:
                                return []
                            pages = (((d.get("data") or {}).get("webPages")) or {}).get("value") or []
                            return [
                                {
                                    "title": str(x.get("name") or "")[:140],
                                    "snippet": str(x.get("summary") or x.get("snippet") or "")[:450],
                                    "url": str(x.get("url") or ""),
                                    "source": f"Bocha/{x.get('siteName')}" if x.get("siteName") else "Bocha",
                                    "published": str(x.get("datePublished") or x.get("dateLastCrawled") or "")[:16],
                                }
                                for x in pages[:5]
                                if x.get("name")
                            ]
                elif pname == "brave_search":
                    async with session.get(
                        "https://api.search.brave.com/res/v1/web/search",
                        headers={"X-Subscription-Token": api_key, "Accept": "application/json"},
                        params={"q": query, "count": 5},
                    ) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            results = ((d.get("web") or {}).get("results")) or []
                            return [
                                {
                                    "title": str(x.get("title") or "")[:140],
                                    "snippet": str(x.get("description") or "")[:360],
                                    "url": str(x.get("url") or ""),
                                    "source": "Brave",
                                    "published": str(x.get("age") or "")[:16],
                                }
                                for x in results[:5]
                                if x.get("title")
                            ]
            except Exception as exc:
                logger.debug("Configured web search provider %s failed: %s", pname, exc)
            return []

        merged: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            batches = await asyncio.gather(*(_call_one(session, n) for n in selected_names), return_exceptions=True)
            for batch in batches:
                if not isinstance(batch, list):
                    continue
                for item in batch:
                    u = (item.get("url") or "").strip()
                    if u and u in seen_urls:
                        continue
                    if u:
                        seen_urls.add(u)
                    merged.append(item)
        return merged[:8]

    async def _tool_web_investigate_search(self, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """Run dynamic multi-angle open-web investigative searches (orders/factories/channels OR move root-cause)."""
        import asyncio
        import json as _json
        import re as _re
        import urllib.parse
        import xml.etree.ElementTree as ET
        import aiohttp
        from app.services.system_trust import client_ssl_context

        raw_queries = args.get("queries") or []
        if isinstance(raw_queries, str):
            raw_queries = [raw_queries]
        recency = str(args.get("recency") or "90d").strip().lower()

        def _compact_query(q: str, max_terms: int = 3) -> str:
            """Keep search queries crisp (2-4 terms) so search engines don't return 0 hits on 10-word AND chains."""
            cleaned = _re.sub(r'["\'""]', " ", q or "").strip()
            parts = [p for p in cleaned.split() if p and p.upper() != "OR"]
            if len(parts) <= max_terms:
                return " ".join(parts)
            return " ".join(parts[:max_terms])

        queries = [_compact_query(str(q), max_terms=4) for q in raw_queries if str(q).strip()][:4]
        market = str(args.get("market") or "a_share").strip().lower()
        if not queries:
            return {"queries": [], "findings": []}, "未提供全网检索关键词"

        _NOISE = (
            "实时汇率", "今日价格", "汇率与计算", "转换为", "兑 ", "price today",
            "live price", "price prediction", "calculator", "converter",
        )

        def _clean_html(s: str) -> str:
            return _re.sub(r"<[^>]+>", "", s or "").strip()

        timeout = aiohttp.ClientTimeout(total=8)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        hdrs = {"User-Agent": "Mozilla/5.0 AlphaLoopResearch/2.5", "Accept": "application/json,application/xml,text/xml"}

        async def _em_cms_search(session: aiohttp.ClientSession, q: str) -> list[dict[str, str]]:
            param_obj = {
                "uid": "",
                "keyword": q,
                "type": ["cmsArticleWebOld"],
                "client": "web",
                "clientType": "web",
                "clientVersion": "curr",
                "param": {
                    "cmsArticleWebOld": {
                        "searchScope": "default",
                        "sort": "default",
                        "pageIndex": 1,
                        "pageSize": 5,
                    }
                },
            }
            url = "https://search-api-web.eastmoney.com/search/jsonp?cb=&param=" + urllib.parse.quote(_json.dumps(param_obj, ensure_ascii=False))
            try:
                async with session.get(url, headers=hdrs) as r:
                    if r.status != 200:
                        return []
                    raw = (await r.text()).strip()
                    if raw.startswith("(") and raw.endswith(")"):
                        raw = raw[1:-1]
                    d = _json.loads(raw)
                articles = ((d or {}).get("result") or {}).get("cmsArticleWebOld") or []
                out = []
                for a in articles[:5]:
                    title = _clean_html(str(a.get("title") or ""))
                    if not title or any(p in title.lower() for p in _NOISE):
                        continue
                    out.append({
                        "query": q,
                        "title": title[:140],
                        "snippet": _clean_html(str(a.get("content") or ""))[:260],
                        "published": str(a.get("date") or "")[:16],
                        "source": "东方财富财经库",
                        "url": str(a.get("url") or ""),
                    })
                return out
            except Exception:
                return []

        async def _gnews_search(session: aiohttp.ClientSession, q: str, with_when: bool = True) -> list[dict[str, str]]:
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in q)
            q_eff = f"{q} when:{recency}" if (with_when and recency in ("7d", "30d", "60d", "90d", "1y")) else q
            params = (
                {"q": q_eff, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"}
                if has_cjk
                else {"q": q_eff, "hl": "en-US", "gl": "US", "ceid": "US:en"}
            )
            url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
            try:
                async with session.get(url, headers=hdrs) as r:
                    if r.status != 200:
                        return []
                    xml_txt = await r.text()
                root = ET.fromstring(xml_txt)
                out = []
                for item in root.findall(".//item")[:8]:
                    title = (item.findtext("title") or "").strip()
                    if not title or any(p in title.lower() for p in _NOISE):
                        continue
                    out.append({
                        "query": q,
                        "title": title[:140],
                        "snippet": _clean_html(item.findtext("description") or "")[:200],
                        "published": (item.findtext("pubDate") or "")[:22],
                        "source": (item.findtext("source") or "Google News").strip(),
                        "url": (item.findtext("link") or "").strip(),
                    })
                    if len(out) >= 4:
                        break
                return out
            except Exception:
                return []

        async def _fetch_article_excerpt(session: aiohttp.ClientSession, article_url: str) -> str:
            if not article_url or not article_url.startswith("http") or "news.google.com" in article_url:
                return ""
            try:
                async with session.get(
                    f"https://r.jina.ai/{article_url}",
                    headers={"User-Agent": "AlphaLoopResearch/2.5", "X-Return-Format": "markdown"},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status != 200:
                        return ""
                    txt = await r.text()
                cleaned = _re.sub(r"!\[[^\]]*\]\([^)]+\)", "", txt)
                cleaned = _re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
                lines = [
                    ln.strip()
                    for ln in cleaned.splitlines()
                    if len(ln.strip()) >= 18 and not ln.strip().startswith(("URL Source:", "Markdown Content:", "Title:", "http"))
                ]
                return " ".join(lines[:10])[:700]
            except Exception:
                return ""

        findings: list[dict[str, str]] = []
        seen_titles: set[str] = set()
        used_engine = "东方财富全网财经库 + Google News 时效检索"

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            provider_tasks = [self._search_configured_web_provider(q, recency=recency) for q in queries]
            builtin_tasks = []
            for q in queries:
                if market in ("a_share", "hk_stock", "all") or any("\u4e00" <= ch <= "\u9fff" for ch in q):
                    builtin_tasks.append(_em_cms_search(session, q))
                builtin_tasks.append(_gnews_search(session, q, with_when=True))

            prov_results, builtin_results = await asyncio.gather(
                asyncio.gather(*provider_tasks, return_exceptions=True),
                asyncio.gather(*builtin_tasks, return_exceptions=True),
            )

            prov_hits = 0
            for q, res in zip(queries, prov_results):
                if isinstance(res, list) and res:
                    prov_hits += len(res)
                    for item in res:
                        t = item.get("title", "")
                        key = t[:32].lower()
                        if t and key not in seen_titles:
                            seen_titles.add(key)
                            item["query"] = q
                            findings.append(item)
            if prov_hits > 0:
                used_engine = f"租户配置搜索源 + {used_engine}"

            for res in builtin_results:
                if isinstance(res, list):
                    for item in res:
                        t = item.get("title", "")
                        key = t[:32].lower()
                        if t and key not in seen_titles:
                            seen_titles.add(key)
                            findings.append(item)

            # Automatic 2-term simplified retry if initial queries got < 3 hits (prevents 0-hit failures!)
            if len(findings) < 3:
                retry_qs = list(dict.fromkeys(_compact_query(q, max_terms=2) for q in queries))[:3]
                retry_tasks = []
                for rq in retry_qs:
                    if market in ("a_share", "hk_stock", "all") or any("\u4e00" <= ch <= "\u9fff" for ch in rq):
                        retry_tasks.append(_em_cms_search(session, rq))
                    retry_tasks.append(_gnews_search(session, rq, with_when=False))
                retry_res = await asyncio.gather(*retry_tasks, return_exceptions=True)
                for res in retry_res:
                    if isinstance(res, list):
                        for item in res:
                            t = item.get("title", "")
                            key = t[:32].lower()
                            if t and key not in seen_titles:
                                seen_titles.add(key)
                                findings.append(item)

            # Deep-read top 2 directly readable article URLs (EastMoney / Tavily / Bocha / Brave) for full body context!
            readable = [f for f in findings if f.get("url") and "news.google.com" not in f["url"]][:2]
            if readable:
                bodies = await asyncio.gather(
                    *(_fetch_article_excerpt(session, f["url"]) for f in readable),
                    return_exceptions=True,
                )
                for f, body in zip(readable, bodies):
                    if isinstance(body, str) and len(body) > len(f.get("snippet") or ""):
                        f["snippet"] = body

        findings = findings[:14]
        top_titles = " | ".join(f["title"][:48] for f in findings[:3])
        summary = (
            f"自主全网调研完成（{used_engine}，覆盖 {len(queries)} 个调研维度，命中 {len(findings)} 条去重线索）：{top_titles}"
            if findings
            else f"已完成 {len(queries)} 组全网关键词检索，暂无高相关新增线索"
        )
        return {
            "queries": queries,
            "engine": used_engine,
            "findings": findings,
        }, summary

"""Multi-Agent Research Orchestrator v3.1 (Fast Parallel Tool Gathering + 4 Research Modes + Live Trace).

Pipeline:
  Stage 0/1a (Parallel Tool Gathering, ~1.5s):
      Concurrently executes all real data/compute tools for active specialists + mode-specific
      discovery tools (`scan_industry_candidates` / `scan_market_leaderboard`) and records
      sequential `[E#]` entries into the EvidenceLedger, streaming them immediately to `on_stage`.
  Stage 1b (Parallel Specialists, ~10s):
      All specialists synthesize grounded, evidence-cited Chinese briefs concurrently in ONE
      LLM pass each (avoiding 3-4x sequential tool-calling roundtrip timeouts).
  Stage 2 (Adversarial Bull vs Bear Debate):
      Bull Researcher -> Bear Devil's Advocate (Thesis-Review & Pre-Mortem) arguing over the
      exact same `[E#]` EvidenceLedger, streaming each speaker live via `on_stage`.
  Stage 3 (CIO Judge):
      Synthesizes all specialist reports, debate transcript, research mode directive, and
      mounted market Skills into a strictly validated ResearchReportData + optional
      `discovered_picks` + full orchestration trace.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.schemas.research_v2 import ResearchReportData
from app.services.llm_service import LLMResponse, LLMService
from app.services.research import report_builder
from app.services.research.report_builder import (
    _compute_kline_metrics,
    _decode_report_dict,
    _fetch_macro_anchor_summary,
    _fetch_sector_anchor_summary,
    _parse_report_json,
)
from app.services.research.spec_loader import (
    AgentSpec,
    load_effective_agent_specs,
    select_skills_for_market,
)
from app.services.research.tool_registry import (
    EvidenceLedger,
    ResearchToolRegistry,
)

logger = logging.getLogger(__name__)


class ResearchLLMError(RuntimeError):
    """Raised when the upstream LLM fails — never fabricate fake verdicts."""

    def __init__(self, message: str, *, trace: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.trace = trace or {}


_MODE_LABELS: dict[str, str] = {
    "target_trading": "标的交易与配置研判",
    "philosophy": "投资理念大师框架研判",
    "industry_discovery": "产业前景与潜力公司挖掘",
    "board_screening": "热门榜单与短期异动掘金",
}

_HORIZON_LABELS: dict[str, str] = {
    "short": "短期波段（1–10 个交易日）",
    "medium": "中期趋势（2–8 周）",
    "long": "中长线配置（3–12 个月）",
}

_TRACK_LABELS: dict[str, str] = {
    "fundamental_deep": "深度基本面与产业预测轨（财报 + 官网/订单/建厂/渠道全网调研）",
    "tactical_momentum": "短期异动与识庄交易轨（量价结构 + 涨跌根因溯源 + K线识庄/止跌）",
}


def _resolve_research_track(*, mode: str, horizon: str, market: str) -> str:
    m = (mode or "target_trading").strip().lower()
    h = (horizon or "medium").strip().lower()
    mkt = (market or "crypto").strip().lower()
    if m in ("philosophy", "industry_discovery"):
        return "fundamental_deep"
    if m == "target_trading" and h == "long" and mkt != "crypto":
        return "fundamental_deep"
    return "tactical_momentum"


async def _plan_investigative_queries(
    llm_service: LLMService,
    *,
    track: str,
    symbol: str,
    display_name: str,
    market: str,
    mode: str,
    user_prompt: str,
    market_metrics: dict[str, Any] | None,
    llm_provider: str | None,
    llm_model: str | None,
) -> tuple[list[str], int]:
    """Autonomously plan 3-4 tailored open-web investigative search queries (no rigid static queries)."""
    target_label = display_name or symbol.split("/")[0].split(".")[0]
    chg = (market_metrics or {}).get("daily_change_pct")
    chg_note = f"最新涨跌幅 {chg:+.2f}%" if isinstance(chg, (int, float)) else ""

    if track == "fundamental_deep":
        fallback = [
            f"{target_label} 订单 客户",
            f"{target_label} 建厂 产能",
            f"{target_label} 2026 业绩",
            f"{target_label} 毛利率 竞争",
        ]
        planner_sys = (
            "你是顶级买方产业与基本面研究员。请根据目标公司/行业，自主规划 4 条**极简、高命中率**的搜索引擎检索词，"
            "分别覆盖：1) 订单/核心客户；2) 建厂/扩产产能；3) 上下游成本与竞争；4) 下季业绩/新产品。\n"
            "【硬性要求】每条检索词只能包含 2 到 3 个核心词（用空格分隔，总长度不超过 16 字，严禁堆砌 5 个以上关键词，严禁加引号！）。"
            "例如 [\"宁德时代 订单 客户\", \"宁德时代 建厂 产能\", \"宁德时代 毛利率 碳酸锂\", \"宁德时代 2026 业绩\"]。"
            "仅返回 JSON 字符串数组，不要解释。"
        )
    else:
        move_kw = "暴涨 原因" if (isinstance(chg, (int, float)) and chg >= 3) else "大跌 原因" if (isinstance(chg, (int, float)) and chg <= -3) else "异动 催化"
        if market == "crypto":
            base = symbol.split("/")[0]
            fallback = [
                f"{target_label} {base} news",
                f"{base} Binance listing",
                f"{base} token unlock",
            ]
        else:
            fallback = [
                f"{target_label} {move_kw}",
                f"{target_label} 资金 异动",
                f"{target_label} 最新公告 订单",
            ]
        planner_sys = (
            "你是资深短期异动与事件驱动交易侦探。请根据目标资产和最新涨跌，自主规划 3 条**极简、高命中率**的搜索引擎检索词，"
            "查明推动它大幅上涨或下跌的真实根因（上币/解锁/公告/资金/行业催化）。\n"
            "【硬性要求】每条检索词只能包含 2 到 3 个核心词（用空格分隔，英文币种优先用英文短词，严禁堆砌 5 个以上词或引号！）。"
            "例如 [\"Magma Finance Sui\", \"MAGMA Binance\", \"MAGMA token unlock\"]。"
            "仅返回 JSON 字符串数组，不要解释。"
        )

    planner_user = (
        f"标的：{target_label} ({symbol}) | 市场：{market} | 模式：{mode} | {chg_note}\n"
        f"用户问题：{user_prompt or '全面深度研判'}\n"
        "请输出 JSON 字符串数组："
    )
    try:
        resp = await llm_service.chat(
            [
                {"role": "system", "content": planner_sys},
                {"role": "user", "content": planner_user},
            ],
            temperature=0.2,
            max_tokens=320,
            provider_name=llm_provider,
            role="fast",
            model_override=llm_model,
        )
        raw = (resp.content or "").strip()
        s_idx = raw.find("[")
        e_idx = raw.rfind("]")
        if s_idx != -1 and e_idx > s_idx:
            arr = json.loads(raw[s_idx : e_idx + 1])
            cleaned = [str(x).strip() for x in arr if isinstance(x, str) and len(str(x).strip()) >= 3][:4]
            if len(cleaned) >= 2:
                return cleaned, resp.tokens_used
        return fallback, resp.tokens_used
    except Exception:
        return fallback, 0


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _build_mode_directive(
    *,
    research_mode: str,
    research_horizon: str,
    investment_philosophy: str | None,
) -> str:
    mode = (research_mode or "target_trading").strip().lower()
    horizon_cn = _HORIZON_LABELS.get(research_horizon, _HORIZON_LABELS["medium"])

    if mode == "philosophy":
        phil = (investment_philosophy or "巴菲特价值护城河（护城河、ROE/现金流、安全边际与长期复利）").strip()
        return (
            f"【投研模式：投资理念大师框架研判｜选定理念：{phil}｜评估视角：{horizon_cn}】\n"
            f"- 严禁退化成短线 K 线/T+1 追涨杀跌建议！必须严格站在「{phil}」的核心原则与检查清单下审视标的。\n"
            "- 重点拆解：商业模式护城河、ROE/盈利增速与估值安全边际（PE/PB/市值）、管理层与治理公告、周期位置与逆向赔率。\n"
            "- 结论须明确回答：以该投资理念衡量，当前是否具备「好生意 + 好价格 + 安全边际」，以及长期持有/分批建仓或放弃的核心理由。"
        )
    if mode == "industry_discovery":
        return (
            f"【投研模式：产业前景与潜力公司挖掘｜评估视角：{horizon_cn}】\n"
            "- 核心目标不是单只标的短线择时，而是：拆解该产业/赛道的景气周期、上中下游价值分配与技术/产能壁垒，并基于 `[E#]` 产业扫描证据横向对比多家公司，挖掘 **3–5 家最具潜力的候选公司/标的**。\n"
            "- CIO 最终 JSON 除常规字段外，**必须额外包含 `discovered_picks` 数组**（3–5 条），每条格式：\n"
            '  `{"symbol":"代码如300750.SZ","name":"中文名","role_in_chain":"产业链定位","metric":"估值/涨跌关键数据 [E#]","thesis":"核心看多与差异化壁垒","catalyst":"近期催化","risk":"核心风险与证伪点","horizon":"中长期/中期"}`'
        )
    if mode == "board_screening":
        return (
            f"【投研模式：热门榜单与短期异动掘金｜评估视角：{horizon_cn}】\n"
            "- 核心目标是：基于 `[E#]` 实时成交活跃榜/异动榜、全市场扫描器命中记录与反操纵雷达，**先剔除高危拉砸/流动性陷阱标的**，再筛选出 **3–5 只短期可重点跟踪的高赔率候选标的**。\n"
            "- CIO 最终 JSON 除常规字段外，**必须额外包含 `discovered_picks` 数组**（3–5 条），每条格式：\n"
            '  `{"symbol":"代码","name":"名称","role_in_chain":"榜单/异动标签","metric":"涨幅/量比/成交额 [E#]","thesis":"短期资金与结构逻辑","catalyst":"触发确认条件","risk":"失效止损与识庄预警","horizon":"短线1-5日"}`'
        )
    return (
        f"【投研模式：标的交易与配置研判｜主周期：{horizon_cn}】\n"
        f"- 请以「{horizon_cn}」为主视角，同时在 `trading_implication` 中清晰分层给出：\n"
        "  1) **近期交易节奏（1–10日）**：观察入场位、放量/破位确认条件、失效止损位与仓位上限；\n"
        "  2) **中长线配置视角（1–12个月）**：结合基本面估值（PE/PB/ROE/增速）、行业景气与回撤安全边际判断是否值得左侧分批或右侧趋势配置。"
    )


def _default_args_for_tool(
    tool_name: str,
    *,
    symbol: str,
    market: str,
    timeframe: str,
    user_prompt: str,
) -> dict[str, Any]:
    if tool_name == "get_price_and_technicals":
        return {"symbol": symbol, "timeframe": timeframe}
    if tool_name == "get_factor_lab_scores":
        return {"symbol": symbol, "timeframe": timeframe}
    if tool_name == "get_realtime_news":
        return {"symbol": symbol, "market": market, "limit": 8}
    if tool_name == "get_sentiment_and_onchain":
        return {"symbol": symbol, "market": market}
    if tool_name == "get_manipulation_radar":
        return {"symbol": symbol, "market": market}
    if tool_name == "get_app_signals_and_scanner":
        return {"symbol": symbol, "market": market}
    if tool_name == "search_rag_knowledge":
        q = f"{symbol} {user_prompt}".strip() if user_prompt else f"{symbol} {market} 策略 风险"
        return {"query": q[:160], "top_k": 4}
    if tool_name == "recall_past_decisions":
        return {"symbol": symbol, "limit": 4}
    if tool_name == "scan_industry_candidates":
        q = symbol if symbol.upper().startswith("SECTOR:") else (user_prompt or symbol)
        return {"query": q[:160], "market": market, "limit": 6}
    if tool_name == "scan_market_leaderboard":
        board_type = "momentum" if any(k in (user_prompt or "") for k in ("涨幅", "强势", "动量", "异动")) else "active"
        return {"market": market, "board_type": board_type, "limit": 8}
    if tool_name == "get_crypto_derivatives_and_dex":
        return {"symbol": symbol}
    if tool_name == "get_equity_fundamentals_and_flow":
        return {"symbol": symbol, "market": market}
    if tool_name == "get_asset_profile_and_news":
        return {"symbol": symbol, "market": market, "query": user_prompt[:120]}
    if tool_name == "get_financial_statements":
        return {"symbol": symbol, "market": market}
    if tool_name == "get_brokerage_consensus":
        return {
            "symbol": symbol,
            "market": market,
            "industry_query": user_prompt[:80] if (symbol.startswith(("INDUSTRY:", "SECTOR:")) or market == "all") else "",
        }
    if tool_name == "fetch_company_official_site":
        return {"symbol": symbol, "market": market}
    if tool_name == "web_investigate_search":
        return {"symbol": symbol, "market": market, "queries": [f"{symbol} {user_prompt}"[:100]]}
    return {"symbol": symbol}


_MARKET_PROFILE_LABELS: dict[str, str] = {
    "crypto_dex": "Crypto 链上 DEX 代币",
    "crypto_perp": "Crypto 永续合约",
    "crypto_cex": "Crypto CEX 现货/衍生品",
    "crypto": "Crypto 加密市场",
    "a_share": "沪深 A 股（T+1）",
    "hk_stock": "香港联交所港股",
    "us_stock": "美国股票市场",
    "macro": "全市场宏观/跨资产",
}


def _route_specialist_tools_for_market(
    spec_name: str,
    base_tools: list[str],
    *,
    market: str,
    asset_subtype: str | None,
    mode: str,
    is_non_ticker: bool,
) -> list[str]:
    """Select market- and asset-specific tools instead of running identical generic tools everywhere."""
    mkt = (market or "crypto").strip().lower()
    sub = (asset_subtype or "").strip().lower()
    tools = list(base_tools)

    if mode == "industry_discovery" and spec_name in ("field_researcher", "quant"):
        tools.append("scan_industry_candidates")
    elif mode == "board_screening" and spec_name == "quant":
        tools.append("scan_market_leaderboard")

    if not is_non_ticker:
        if mkt == "crypto":
            if spec_name == "quant":
                if "get_crypto_derivatives_and_dex" not in tools:
                    tools.insert(0, "get_crypto_derivatives_and_dex")
                if sub == "crypto_dex":
                    tools = [t for t in tools if t not in ("get_price_and_technicals", "get_factor_lab_scores")]
            elif spec_name in ("news_macro", "catalyst_tracer") and "get_asset_profile_and_news" not in tools:
                tools.insert(0, "get_asset_profile_and_news")
        elif mkt in ("a_share", "hk_stock", "us_stock"):
            if spec_name == "quant" and "get_equity_fundamentals_and_flow" not in tools:
                tools.append("get_equity_fundamentals_and_flow")
            elif spec_name in ("news_macro", "catalyst_tracer") and "get_asset_profile_and_news" not in tools:
                tools.insert(0, "get_asset_profile_and_news")
    else:
        tools = [
            t
            for t in tools
            if t
            not in (
                "get_price_and_technicals",
                "get_factor_lab_scores",
                "get_asset_profile_and_news",
                "get_financial_statements",
                "fetch_company_official_site",
            )
        ]

    return list(dict.fromkeys(tools))


def _extract_structured_report(raw_content: str) -> dict[str, Any]:
    """Extract V5 institutional report fields including Track A `earnings_forecast` & Track B `momentum_diagnosis`."""
    try:
        data = _decode_report_dict(raw_content)
    except Exception:
        return {}
    out: dict[str, Any] = {}
    if isinstance(data.get("verdict_headline"), str) and data["verdict_headline"].strip():
        out["verdict_headline"] = data["verdict_headline"].strip()
    if isinstance(data.get("asset_overview"), str) and data["asset_overview"].strip():
        out["asset_overview"] = data["asset_overview"].strip()
    if isinstance(data.get("trade_plan"), dict):
        out["trade_plan"] = data["trade_plan"]
    if isinstance(data.get("scenarios"), list):
        clean_sc = []
        for s in data["scenarios"][:4]:
            if isinstance(s, dict) and (s.get("label") or s.get("trigger")):
                clean_sc.append({
                    "type": str(s.get("type") or "base").lower(),
                    "label": str(s.get("label") or "").strip(),
                    "probability_pct": int(s.get("probability_pct") or 33) if str(s.get("probability_pct") or "").replace(".", "").isdigit() else 33,
                    "trigger": str(s.get("trigger") or "").strip(),
                    "target_range": str(s.get("target_range") or "").strip(),
                    "action": str(s.get("action") or "").strip(),
                })
        if clean_sc:
            out["scenarios"] = clean_sc
    if isinstance(data.get("key_bullets"), list):
        clean_kb = []
        for kb in data["key_bullets"][:6]:
            if isinstance(kb, dict) and (kb.get("title") or kb.get("detail")):
                clean_kb.append({
                    "title": str(kb.get("title") or "").strip(),
                    "detail": str(kb.get("detail") or "").strip(),
                })
        if clean_kb:
            out["key_bullets"] = clean_kb
    if isinstance(data.get("earnings_forecast"), dict):
        ef = data["earnings_forecast"]
        if any(str(ef.get(k) or "").strip() for k in ("revenue_outlook", "profit_outlook", "next_quarter_label")):
            out["earnings_forecast"] = {
                "next_quarter_label": str(ef.get("next_quarter_label") or "").strip(),
                "beat_miss_bias": str(ef.get("beat_miss_bias") or "").strip(),
                "revenue_outlook": str(ef.get("revenue_outlook") or "").strip(),
                "margin_outlook": str(ef.get("margin_outlook") or "").strip(),
                "profit_outlook": str(ef.get("profit_outlook") or "").strip(),
                "key_leading_indicators": [str(x).strip() for x in (ef.get("key_leading_indicators") or []) if str(x).strip()][:5],
                "watch_triggers": str(ef.get("watch_triggers") or "").strip(),
            }
    if isinstance(data.get("momentum_diagnosis"), dict):
        md = data["momentum_diagnosis"]
        if any(str(md.get(k) or "").strip() for k in ("move_root_cause", "rally_runway", "selloff_stabilization")):
            out["momentum_diagnosis"] = {
                "move_root_cause": str(md.get("move_root_cause") or "").strip(),
                "manipulation_verdict": str(md.get("manipulation_verdict") or "").strip(),
                "lifecycle_phase": str(md.get("lifecycle_phase") or "").strip(),
                "catalyst_half_life": str(md.get("catalyst_half_life") or "").strip(),
                "rally_runway": str(md.get("rally_runway") or "").strip(),
                "selloff_stabilization": str(md.get("selloff_stabilization") or "").strip(),
            }
    return out


def _build_market_metrics_panel(ledger: EvidenceLedger) -> dict[str, Any]:
    """Extract deterministic real-time structured metrics from the EvidenceLedger for UI data cards."""
    panel: dict[str, Any] = {}
    for e in ledger.entries:
        d = e.data if isinstance(e.data, dict) else {}
        if e.tool_name == "get_crypto_derivatives_and_dex":
            if isinstance(d.get("perp"), dict) and d["perp"]:
                panel["perp"] = d["perp"]
            if isinstance(d.get("dex"), dict) and d["dex"]:
                panel["dex"] = d["dex"]
        elif e.tool_name == "get_equity_fundamentals_and_flow":
            if isinstance(d.get("fundamentals"), dict) and d["fundamentals"]:
                panel["equity"] = d["fundamentals"]
        elif e.tool_name == "get_financial_statements":
            if d.get("quarters") or d.get("ytd_reports") or d.get("segments"):
                panel["financials"] = {
                    "ytd_reports": (d.get("ytd_reports") or [])[:3],
                    "quarters": (d.get("quarters") or [])[:4],
                    "segments": (d.get("segments") or [])[:6],
                }
        elif e.tool_name == "get_brokerage_consensus":
            if d.get("consensus") or d.get("reports"):
                panel["consensus"] = {
                    **(d.get("consensus") or {}),
                    "reports": (d.get("reports") or [])[:4],
                }
        elif e.tool_name == "fetch_company_official_site":
            if d.get("official_url"):
                panel["official_site"] = {
                    "org_name": d.get("org_name") or "",
                    "url": d.get("official_url") or "",
                    "has_excerpt": bool(d.get("excerpt")),
                }
        elif e.tool_name == "web_investigate_search":
            if d.get("queries") or d.get("findings"):
                panel["web_investigation"] = {
                    "engine": d.get("engine") or "",
                    "queries": (d.get("queries") or [])[:4],
                    "findings_count": len(d.get("findings") or []),
                    "top_findings": (d.get("findings") or [])[:5],
                }
        elif e.tool_name == "get_manipulation_radar":
            panel["radar"] = {
                "risk_score": d.get("risk_score"),
                "live_stage": d.get("live_stage"),
                "stage_label": d.get("stage_label"),
                "drivers": d.get("drivers") or [],
                "kline_patterns": d.get("kline_patterns") or {},
            }
        elif e.tool_name == "get_factor_lab_scores":
            panel["factors"] = {
                "hurst": d.get("hurst_exponent"),
                "z_score": d.get("z_score_20") if d.get("z_score_20") is not None else d.get("z_score"),
                "momentum_20": d.get("momentum_20"),
                "rsv20": d.get("alpha158_rsv20"),
                "corr_pv20": d.get("alpha158_corr_pv20"),
                "vwap_deviation": d.get("vwap_deviation"),
            }
        elif e.tool_name == "get_asset_profile_and_news":
            if isinstance(d.get("profile"), dict) and d["profile"]:
                panel["profile"] = d["profile"]
            if isinstance(d.get("targeted_news"), list) and d["targeted_news"]:
                panel["targeted_news"] = d["targeted_news"][:4]
        elif e.tool_name == "get_price_and_technicals":
            panel["price_tech"] = {
                "last_close": d.get("last_close"),
                "daily_change_pct": d.get("daily_change_pct"),
                "window_high": d.get("window_high"),
                "window_low": d.get("window_low"),
                "ema7": d.get("ema7"),
                "ema20": d.get("ema20"),
                "ema60": d.get("ema60"),
                "rsi14": d.get("rsi14") if d.get("rsi14") is not None else d.get("rsi_14"),
                "macd_hist": d.get("macd_hist"),
                "ann_vol_pct": d.get("annualized_vol_pct") if d.get("annualized_vol_pct") is not None else d.get("annualized_volatility_pct"),
                "max_dd_pct": d.get("max_drawdown_pct"),
                "var_95_pct": d.get("var_95_1bar_pct") if d.get("var_95_1bar_pct") is not None else d.get("var_95_1d_pct"),
                "vol_ratio": d.get("volume_ratio"),
            }
    return panel


async def _gather_specialist_evidence(
    spec: AgentSpec,
    *,
    registry: ResearchToolRegistry,
    symbol: str,
    market: str,
    timeframe: str,
    user_prompt: str,
    routed_tools: list[str] | None = None,
    asset_subtype: str | None = None,
    asset_meta: dict[str, Any] | None = None,
) -> list[str]:
    """Execute market-routed tools for one specialist concurrently and return `[E#]` blocks."""
    tool_names = list(routed_tools if routed_tools is not None else spec.tools)

    async def _run_one(tname: str) -> str:
        targs = _default_args_for_tool(
            tname, symbol=symbol, market=market, timeframe=timeframe, user_prompt=user_prompt
        )
        if tname == "get_crypto_derivatives_and_dex":
            targs["asset_subtype"] = asset_subtype or "crypto_cex"
            if asset_meta:
                targs["asset_meta"] = asset_meta
        res = await registry.execute(tname, targs, agent=spec.name)
        return (
            f"[{res.get('evidence_id')}] {tname}: {res.get('summary')}\n"
            f"{json.dumps(res.get('data'), ensure_ascii=False)[:1400]}"
        )

    if not tool_names:
        return []
    return list(await asyncio.gather(*(_run_one(t) for t in tool_names)))


async def _synthesize_specialist_brief(
    spec: AgentSpec,
    *,
    llm_service: LLMService,
    evidence_blocks: list[str],
    symbol: str,
    market: str,
    timeframe: str,
    analysis_date: str,
    user_prompt: str,
    mode_directive: str,
    skills_block: str,
    extra_context: str,
    llm_provider: str | None,
    llm_model: str | None = None,
) -> tuple[str, int]:
    """Run ONE fast, grounded LLM synthesis call for a specialist using pre-gathered `[E#]` evidence."""
    system_content = f"{spec.instructions}\n\n{mode_directive}\n\nMOUNTED MARKET SKILLS:\n{skills_block}".strip()
    evidence_text = "\n\n".join(evidence_blocks) if evidence_blocks else "暂无外部工具返回数据"
    user_content = (
        f"标的/主题：{symbol}（市场：{market}，周期：{timeframe}，日期：{analysis_date}）\n"
        f"{('用户问题：' + user_prompt + chr(10)) if user_prompt else ''}"
        f"{('前置行情/板块上下文：' + extra_context + chr(10)) if extra_context else ''}"
        "\n以下为系统刚刚实时采集并编号的工具证据（严禁编造外部数字，每条核心判断必须引用 `[E#]`）：\n"
        f"{evidence_text}\n\n"
        "请直接输出简明、高信息密度、严格围绕本次投研模式的中文专业简报（220–380字）。"
    )
    try:
        resp = await llm_service.chat(
            [
                {"role": "system", "content": system_content},
                {"role": "user", "content": user_content},
            ],
            temperature=0.25,
            max_tokens=1100,
            provider_name=llm_provider,
            role=spec.tier,
            model_override=llm_model,
        )
        if resp.content and resp.content.strip():
            return resp.content.strip(), resp.tokens_used
    except Exception as exc:
        logger.warning("Specialist %s synthesis failed: %s", spec.name, exc)

    # Honest factual summary of raw tool lines if this single specialist errored
    return (f"{spec.label} 证据摘要：" + "；".join(b.splitlines()[0] for b in evidence_blocks)[:400]), 0


def _extract_discovered_picks(raw_content: str) -> list[dict[str, Any]]:
    """Extract optional structured `discovered_picks` list from CIO JSON output."""
    try:
        data = _decode_report_dict(raw_content)
    except Exception:
        return []
    raw_picks = data.get("discovered_picks")
    if not isinstance(raw_picks, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_picks[:8]:
        if not isinstance(item, dict):
            continue
        sym = str(item.get("symbol") or "").strip()
        name = str(item.get("name") or sym).strip()
        if not sym and not name:
            continue
        out.append({
            "symbol": sym or name,
            "name": name or sym,
            "role_in_chain": str(item.get("role_in_chain") or item.get("tag") or "").strip(),
            "metric": str(item.get("metric") or "").strip(),
            "thesis": str(item.get("thesis") or "").strip(),
            "catalyst": str(item.get("catalyst") or "").strip(),
            "risk": str(item.get("risk") or "").strip(),
            "horizon": str(item.get("horizon") or "").strip(),
        })
    return out


async def run_multi_agent_research(
    db: Session,
    llm_service: LLMService,
    *,
    symbol: str,
    market: str,
    timeframe: str,
    analysis_date: str,
    selected_analysts: list[str],
    user_prompt: str | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    max_debate_rounds: int = 1,
    max_risk_rounds: int = 1,
    research_mode: str = "target_trading",
    research_horizon: str = "medium",
    investment_philosophy: str | None = None,
    asset_subtype: str | None = None,
    asset_meta: dict[str, Any] | None = None,
    tenant_id: int | None = None,
    on_stage: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[ResearchReportData, LLMResponse | None, str, str, dict[str, Any]]:
    """Execute the fast TradingAgents v3.1 multi-agent research pipeline with live trace streaming."""
    run_start = time.monotonic()
    clean_q = (user_prompt or "").strip()
    sym_u = symbol.strip().upper()
    is_sector = sym_u.startswith("SECTOR:")
    is_board = sym_u.startswith(("BOARD:", "INDUSTRY:"))
    is_macro = sym_u in ("MACRO", "ALL-MARKET") or market.strip().lower() == "macro"
    is_non_ticker = is_sector or is_board or is_macro
    mode = (research_mode or "target_trading").strip().lower()
    horizon = (research_horizon or "medium").strip().lower()
    track = _resolve_research_track(mode=mode, horizon=horizon, market=market)
    track_label = _TRACK_LABELS.get(track, track)

    specs = load_effective_agent_specs(db)
    skills = select_skills_for_market(
        market,
        asset_subtype=asset_subtype,
        research_track=track,
        db=db,
        tenant_id=tenant_id,
    )
    skills_block = "\n\n".join(f"### Skill: {s.name}\n{s.instructions}" for s in skills)
    market_profile_label = _MARKET_PROFILE_LABELS.get(
        (asset_subtype or market or "crypto").lower(),
        _MARKET_PROFILE_LABELS.get((market or "crypto").lower(), market),
    )
    mode_directive = _build_mode_directive(
        research_mode=mode,
        research_horizon=horizon,
        investment_philosophy=investment_philosophy,
    )

    ledger = EvidenceLedger()
    tool_reg = ResearchToolRegistry(db, tenant_id=tenant_id, ledger=ledger)

    # ── Stage 0: Prefetch baseline market snapshot + target display name ──
    market_metrics: dict[str, Any] | None = None
    extra_context = ""
    display_name = ""
    try:
        if is_sector:
            extra_context, market_metrics = await _fetch_sector_anchor_summary(symbol, timeframe)
        elif is_macro:
            extra_context, market_metrics = await _fetch_macro_anchor_summary(timeframe)
        elif not is_board and (asset_subtype or "").lower() != "crypto_dex":
            prefetched_rows = await report_builder.fetch_public_klines(symbol, timeframe)
            if prefetched_rows:
                tool_reg._kline_cache[(sym_u, timeframe)] = prefetched_rows
                market_metrics = _compute_kline_metrics(symbol, timeframe, prefetched_rows)
        if not is_non_ticker and market.strip().lower() in ("a_share", "hk_stock", "us_stock"):
            eq_meta = await tool_reg._fetch_equity_fundamentals(symbol)
            display_name = str((eq_meta or {}).get("name") or "").strip()
    except Exception:
        market_metrics = None

    routed_tools_flat: list[str] = []
    planned_queries: list[str] = []
    active_specialists: list[AgentSpec] = []

    def _emit_stage(stage: str, detail: str, extra: dict[str, Any] | None = None) -> None:
        if on_stage is None:
            return
        payload: dict[str, Any] = {
            "stage": stage,
            "detail": detail,
            "research_mode": mode,
            "research_horizon": horizon,
            "research_track": track,
            "research_track_label": track_label,
            "investment_philosophy": investment_philosophy,
            "market_profile": market_profile_label,
            "asset_subtype": asset_subtype,
            "market_snapshot": market_metrics,
            "skills_applied": [s.name for s in skills],
            "specialists": [sp.name for sp in active_specialists],
            "specialist_meta": [
                {"id": sp.name, "label": sp.label, "description": sp.description}
                for sp in active_specialists
            ],
            "planned_queries": list(planned_queries),
            "routed_tools": list(routed_tools_flat),
            "tool_calls": ledger.to_trace_list(),
            "elapsed_ms": int((time.monotonic() - run_start) * 1000),
        }
        if extra:
            payload.update(extra)
        on_stage(payload)

    # ── Stage 0.5: V5 Dual-Track Specialist Routing + Autonomous Query Planning ──
    if track == "fundamental_deep":
        preferred_names = ("financial_analyst", "field_researcher", "valuation_moat")
    else:
        preferred_names = ("quant", "catalyst_tracer", "radar_risk")

    for sp_name in preferred_names:
        if sp_name in specs and specs[sp_name].enabled:
            active_specialists.append(specs[sp_name])
    for sp in specs.values():
        if not sp.is_builtin and sp.enabled and sp.stage == "specialist":
            active_specialists.append(sp)
    if not active_specialists:
        active_specialists = [
            specs[k] for k in ("quant", "news_macro", "radar_risk") if k in specs and specs[k].enabled
        ] or [specs[k] for k in ("quant", "news_macro", "radar_risk") if k in specs]

    # Globally deduplicate tools across all specialists so no tool runs twice
    unique_tool_owner: dict[str, str] = {}
    routed_plan: dict[str, list[str]] = {}
    for sp in active_specialists:
        rtools = _route_specialist_tools_for_market(
            sp.name,
            sp.tools,
            market=market,
            asset_subtype=asset_subtype,
            mode=mode,
            is_non_ticker=is_non_ticker,
        )
        routed_plan[sp.name] = rtools
        for t in rtools:
            if t not in unique_tool_owner:
                unique_tool_owner[t] = sp.name
                routed_tools_flat.append(t)

    # Auto-attach enabled External MCP server tools configured for the active track
    try:
        from app.models.research_extensions import ExternalMcpServer

        mq = db.query(ExternalMcpServer).filter(
            ExternalMcpServer.enabled.is_(True),
            ExternalMcpServer.status == "active",
        )
        if tenant_id is not None:
            mq = mq.filter((ExternalMcpServer.tenant_id == tenant_id) | (ExternalMcpServer.tenant_id.is_(None)))
        ext_owner = "field_researcher" if track == "fundamental_deep" else "catalyst_tracer"
        if ext_owner not in routed_plan and active_specialists:
            ext_owner = active_specialists[0].name
        _track_aliases = {
            "fundamental": "fundamental_deep",
            "deep": "fundamental_deep",
            "momentum": "tactical_momentum",
            "tactical": "tactical_momentum",
        }
        for srv in mq.order_by(ExternalMcpServer.id.asc()).all():
            attach = {_track_aliases.get(str(x).lower(), str(x).lower()) for x in (srv.auto_attach_tracks or [])}
            if "all" in attach or track in attach:
                for dt in (srv.discovered_tools or [])[:2]:
                    tname = str(dt.get("name") or "").strip()
                    if not tname:
                        continue
                    full_mcp = f"mcp:{srv.name}:{tname}"
                    if full_mcp not in unique_tool_owner:
                        unique_tool_owner[full_mcp] = ext_owner
                        routed_tools_flat.append(full_mcp)
                        routed_plan.setdefault(ext_owner, []).append(full_mcp)
    except Exception:
        pass

    planner_tokens = 0
    if "web_investigate_search" in unique_tool_owner:
        _emit_stage(
            "gathering_tools",
            f"已切换至「{track_label}」，正在自主规划全网调研维度（官网/订单/建厂/渠道/涨跌根因）…",
        )
        planned_queries, planner_tokens = await _plan_investigative_queries(
            llm_service,
            track=track,
            symbol=symbol,
            display_name=display_name or (clean_q[:20] if is_non_ticker else ""),
            market=market,
            mode=mode,
            user_prompt=clean_q,
            market_metrics=market_metrics,
            llm_provider=llm_provider,
            llm_model=llm_model,
        )

    _emit_stage(
        "gathering_tools",
        f"已启动「{track_label}」专属席位（{' / '.join(sp.label for sp in active_specialists)}），正在并发拉取财报、官网与全网实盘线索…",
    )

    async def _run_unique_tool(tname: str, owner_agent: str) -> tuple[str, str]:
        targs = _default_args_for_tool(
            tname, symbol=symbol, market=market, timeframe=timeframe, user_prompt=clean_q
        )
        if tname == "get_crypto_derivatives_and_dex":
            targs["asset_subtype"] = asset_subtype or "crypto_cex"
            if asset_meta:
                targs["asset_meta"] = asset_meta
        elif tname == "web_investigate_search" and planned_queries:
            targs["queries"] = list(planned_queries)
            targs["recency"] = "90d" if track == "fundamental_deep" else "30d"
        elif tname.startswith("mcp:"):
            targs = {
                "symbol": symbol,
                "market": market,
                "query": f"{display_name or symbol} {clean_q}".strip()[:120],
                "user_prompt": clean_q,
            }
        res = await tool_reg.execute(tname, targs, agent=owner_agent)
        # Preserve rich multi-quarter financial / official site / web findings context
        data_cap = 1800 if tname in ("get_financial_statements", "web_investigate_search", "fetch_company_official_site", "get_brokerage_consensus") else 1100
        block = (
            f"[{res.get('evidence_id')}] {tname}: {res.get('summary')}\n"
            f"{json.dumps(res.get('data'), ensure_ascii=False)[:data_cap]}"
        )
        return tname, block

    # Execute price/kline tools FIRST if needed by live manipulation radar, or concurrently in 2 fast waves
    # Wave 1: price + derivatives/dex + profile + news + sentiment + factors + signals + rag + recall (all parallel!)
    # Wave 2: manipulation radar (uses cached klines populated by Stage 0 / price tool for instant live risk_score!)
    wave1_tools = [(t, o) for t, o in unique_tool_owner.items() if t != "get_manipulation_radar"]
    wave2_tools = [(t, o) for t, o in unique_tool_owner.items() if t == "get_manipulation_radar"]

    tool_blocks_by_name: dict[str, str] = {}
    if wave1_tools:
        w1_res = await asyncio.gather(*(_run_unique_tool(t, o) for t, o in wave1_tools), return_exceptions=True)
        for item in w1_res:
            if isinstance(item, tuple):
                tool_blocks_by_name[item[0]] = item[1]
    if wave2_tools:
        w2_res = await asyncio.gather(*(_run_unique_tool(t, o) for t, o in wave2_tools), return_exceptions=True)
        for item in w2_res:
            if isinstance(item, tuple):
                tool_blocks_by_name[item[0]] = item[1]

    # ── Stage 1.5: Autonomous Evidence-Gap Self-Check & 1-Round Follow-Up Investigation ──
    followup_tokens = 0
    if ledger.entries and not is_board:
        gap_baseline = "\n".join(ledger.to_citation_strings())
        gap_sys = (
            "你是买方投研总监，正在审阅第一轮刚采集到的实盘证据账本。请判断是否存在最关键的 1 个未解疑点或证据缺口"
            "（例如：单季毛利率明显下滑的原因、暴涨/暴跌超过20%但新闻尚未解释根因、核心建厂/订单未获核实）。"
            "若有，输出 1-2 条极简短词（每条2-3词，用空格分隔，不要引号）用于立刻补充二次全网追查；若证据已充分则输出空数组 []。"
            "仅返回 JSON 字符串数组，例如 [\"宁德时代 毛利率 原因\"]。"
        )
        try:
            gap_resp = await llm_service.chat(
                [
                    {"role": "system", "content": gap_sys},
                    {"role": "user", "content": f"标的：{display_name or symbol} | 轨道：{track}\n第一轮证据：\n{gap_baseline[:2200]}"},
                ],
                temperature=0.15,
                max_tokens=160,
                provider_name=llm_provider,
                role="fast",
                model_override=llm_model,
            )
            followup_tokens = gap_resp.tokens_used
            raw_g = (gap_resp.content or "").strip()
            s_i, e_i = raw_g.find("["), raw_g.rfind("]")
            if s_i != -1 and e_i > s_i:
                fu_qs = [str(x).strip() for x in json.loads(raw_g[s_i : e_i + 1]) if isinstance(x, str) and len(str(x).strip()) >= 3][:2]
                if fu_qs:
                    planned_queries.extend(q for q in fu_qs if q not in planned_queries)
                    _emit_stage(
                        "gathering_tools",
                        f"发现首轮证据疑点，正在自主发起第二轮追查检索（{' / '.join(fu_qs)}）…",
                    )
                    fu_owner = "field_researcher" if track == "fundamental_deep" else "catalyst_tracer"
                    fu_res = await tool_reg.execute(
                        "web_investigate_search",
                        {"symbol": symbol, "market": market, "queries": fu_qs, "recency": "60d" if track == "fundamental_deep" else "30d"},
                        agent=fu_owner,
                    )
                    fu_block = (
                        f"[{fu_res.get('evidence_id')}] web_investigate_search(二轮追查): {fu_res.get('summary')}\n"
                        f"{json.dumps(fu_res.get('data'), ensure_ascii=False)[:1800]}"
                    )
                    tool_blocks_by_name["web_investigate_followup"] = fu_block
                    for sp in active_specialists:
                        if sp.name in (fu_owner, "financial_analyst", "quant"):
                            routed_plan.setdefault(sp.name, []).append("web_investigate_followup")
        except Exception as exc:
            logger.debug("Stage 1.5 follow-up check skipped: %s", exc)

    # Shared compact cross-agent baseline so every specialist sees [E1..E#] including follow-up!
    shared_baseline_summary = "\n".join(ledger.to_citation_strings())
    specialist_evidence_map: dict[str, list[str]] = {}
    for sp in active_specialists:
        own_blocks = [tool_blocks_by_name[t] for t in routed_plan.get(sp.name, []) if t in tool_blocks_by_name]
        if shared_baseline_summary:
            own_blocks.append(f"【全席位共享实盘证据总览】\n{shared_baseline_summary}")
        specialist_evidence_map[sp.name] = own_blocks

    market_metrics_panel = _build_market_metrics_panel(ledger)

    # ── Stage 1b: Parallel Specialist Synthesis (1 concurrent LLM pass per specialist) ──
    _emit_stage(
        "specialists_running",
        f"已收集 {len(ledger.entries)} 条去重实盘证据，{len(active_specialists)} 席专精分析师正在并行研判…",
        {"market_metrics_panel": market_metrics_panel},
    )

    specialist_results = await asyncio.gather(
        *(
            _synthesize_specialist_brief(
                sp,
                llm_service=llm_service,
                evidence_blocks=specialist_evidence_map.get(sp.name, []),
                symbol=symbol,
                market=market,
                timeframe=timeframe,
                analysis_date=analysis_date,
                user_prompt=clean_q,
                mode_directive=mode_directive,
                skills_block=skills_block,
                extra_context=extra_context,
                llm_provider=llm_provider,
                llm_model=llm_model,
            )
            for sp in active_specialists
        ),
        return_exceptions=True,
    )

    total_tokens = planner_tokens + followup_tokens
    specialist_briefs: dict[str, dict[str, str]] = {}
    for sp, res in zip(active_specialists, specialist_results):
        if isinstance(res, Exception):
            brief_text = f"{sp.label} 执行异常：{str(res)[:120]}"
        else:
            brief_text, tok = res
            total_tokens += tok
        specialist_briefs[sp.name] = {"label": sp.label, "content": brief_text}

    evidence_summary_text = "\n".join(ledger.to_citation_strings()) or "暂无外部工具证据"
    briefs_compiled = "\n\n".join(
        f"## {info['label']} ({key})\n{info['content']}" for key, info in specialist_briefs.items()
    )

    # ── Stage 2: Genuine Multi-Round Adversarial Bull vs Bear Debate (live-streamed per speaker) ──
    rounds = max(1, min(int(max_debate_rounds or 1), 2))
    debate_transcript: list[dict[str, Any]] = []
    bull_spec = specs.get("bull_researcher")
    bear_spec = specs.get("bear_devil_advocate")

    prior_bull = ""
    prior_bear = ""
    for rd in range(1, rounds + 1):
        if bull_spec is not None:
            _emit_stage(
                "debate_bull",
                f"第 {rd}/{rounds} 轮对抗：Bull 多头研究员正在构建做多/机会立论…",
                {"specialist_briefs": specialist_briefs, "debate_transcript": list(debate_transcript)},
            )
            bull_user = (
                f"标的/主题：{symbol}（市场：{market}，周期：{timeframe}）\n"
                f"{('用户问题：' + clean_q + chr(10)) if clean_q else ''}"
                f"{mode_directive}\n\n"
                f"### 专精分析师简报\n{briefs_compiled}\n\n"
                f"### 证据索引\n{evidence_summary_text}\n"
            )
            if prior_bear:
                bull_user += f"\n### 上一轮 Bear 反方质证（请正面回应其最强质疑）\n{prior_bear}\n"
            try:
                b_resp = await llm_service.chat(
                    [
                        {"role": "system", "content": f"{bull_spec.instructions}\n\n{skills_block}"},
                        {"role": "user", "content": bull_user},
                    ],
                    temperature=0.35,
                    max_tokens=1100,
                    provider_name=llm_provider,
                    role=bull_spec.tier,
                    model_override=llm_model,
                )
                prior_bull = b_resp.content.strip()
                total_tokens += b_resp.tokens_used
            except Exception as exc:
                prior_bull = f"多头立论降级（{type(exc).__name__}）：请参考专精分析师证据。"
            debate_transcript.append({
                "round": rd,
                "speaker": "bull",
                "label": bull_spec.label,
                "stance": "bullish",
                "content": prior_bull,
            })

        if bear_spec is not None:
            _emit_stage(
                "debate_bear",
                f"第 {rd}/{rounds} 轮对抗：Bear 空头反方质证官正在逐条拆解漏洞与事前验尸…",
                {"specialist_briefs": specialist_briefs, "debate_transcript": list(debate_transcript)},
            )
            bear_user = (
                f"标的/主题：{symbol}（市场：{market}，周期：{timeframe}）\n"
                f"{('用户问题：' + clean_q + chr(10)) if clean_q else ''}"
                f"{mode_directive}\n\n"
                f"### 专精分析师简报\n{briefs_compiled}\n\n"
                f"### 证据索引\n{evidence_summary_text}\n\n"
                f"### 第 {rd} 轮 Bull 多头原话立论（请逐条拆解漏洞并做事前验尸）\n{prior_bull}\n"
            )
            try:
                r_resp = await llm_service.chat(
                    [
                        {"role": "system", "content": f"{bear_spec.instructions}\n\n{skills_block}"},
                        {"role": "user", "content": bear_user},
                    ],
                    temperature=0.3,
                    max_tokens=1100,
                    provider_name=llm_provider,
                    role=bear_spec.tier,
                    model_override=llm_model,
                )
                prior_bear = r_resp.content.strip()
                total_tokens += r_resp.tokens_used
            except Exception as exc:
                prior_bear = f"空头质证降级（{type(exc).__name__}）：请务必严守止损与仓位上限。"
            debate_transcript.append({
                "round": rd,
                "speaker": "bear",
                "label": bear_spec.label,
                "stance": "bearish",
                "content": prior_bear,
            })

    # ── Stage 3: CIO Judge Final Synthesis ──
    _emit_stage(
        "cio_judging",
        "投委会主席（CIO）正在综合全部证据账本与多空交锋实录生成最终结构化报告…",
        {"specialist_briefs": specialist_briefs, "debate_transcript": list(debate_transcript)},
    )

    debate_text = "\n\n".join(
        f"【第 {t['round']} 轮 · {t['label']}】\n{t['content']}" for t in debate_transcript
    )
    cio_spec = specs["cio_judge"]
    # Provide CIO with BOTH concise citations AND structured real metrics digest so it never contradicts valid specialist metrics
    structured_digest = json.dumps(market_metrics_panel, ensure_ascii=False)[:3600] if market_metrics_panel else ""
    track_required_block = (
        "【Track A 必填】务必完整填写 `earnings_forecast`（基于多季度财报 + 官网/订单/建厂/渠道全网线索 + 卖方一致预期，给出下一季度营收/毛利率/净利前瞻与 Beat/Miss 偏向），`momentum_diagnosis` 可省略或置 null。"
        if track == "fundamental_deep"
        else "【Track B 必填】务必完整填写 `momentum_diagnosis`（明确回答：推动大幅涨跌的真实根因、历史90期K线操纵前科审计、当前所处生命周期阶段、还能推动上涨多久、下跌是否已经止住），`earnings_forecast` 可省略或置 null。"
    )
    cio_user = (
        f"请对标的/主题 {symbol}（{display_name + ' · ' if display_name else ''}市场：{market}，画像：{market_profile_label}，研究轨道：{track_label}，周期：{timeframe}，日期：{analysis_date}）作出最终投委会裁决。\n"
        f"{('用户核心问题：' + clean_q + chr(10)) if clean_q else ''}"
        f"风控审查深度：{max_risk_rounds} 轮。\n\n"
        f"=== 本次投研模式与输出框架 ===\n{mode_directive}\n{track_required_block}\n\n"
        f"=== 挂载的市场技能规则 ===\n{skills_block}\n\n"
        f"=== 实盘证据账本（所有事实必须引用 [E#]） ===\n{evidence_summary_text}\n\n"
        f"{('=== 结构化实盘指标明细（财报/卖方预测/链上/雷达） ===' + chr(10) + structured_digest + chr(10) + chr(10)) if structured_digest else ''}"
        f"=== 专精分析师简报 ===\n{briefs_compiled}\n\n"
        f"=== Bull vs Bear 真对抗辩论实录 ===\n{debate_text}\n\n"
        "请严格按 System Prompt 定义的 JSON Schema 输出完整中文裁决（纯 JSON，不要输出 Markdown 代码块标记，务必包含 verdict_headline / asset_overview / trade_plan / scenarios / key_bullets 以及当前轨道必填的 earnings_forecast 或 momentum_diagnosis）。"
    )
    input_hash = _sha256(cio_user)

    final_llm_resp: LLMResponse | None = None
    cio_error: str | None = None
    discovered_picks: list[dict[str, Any]] = []
    structured_report: dict[str, Any] = {}
    try:
        final_llm_resp = await llm_service.chat(
            [
                {"role": "system", "content": cio_spec.instructions},
                {"role": "user", "content": cio_user},
            ],
            temperature=0.25,
            max_tokens=8192,
            provider_name=llm_provider,
            role="default",
            model_override=llm_model,
        )
        total_tokens += final_llm_resp.tokens_used
        final_llm_resp.tokens_used = total_tokens
        final_llm_resp.latency_ms = int((time.monotonic() - run_start) * 1000)
        output_hash = _sha256(final_llm_resp.content)
        discovered_picks = _extract_discovered_picks(final_llm_resp.content)
        structured_report = _extract_structured_report(final_llm_resp.content)
        try:
            report = _parse_report_json(final_llm_resp.content, symbol, market, timeframe)
        except Exception as parse_exc:
            logger.warning("CIO judge JSON parse fallback (%s): salvaging prose", parse_exc)
            prose = (final_llm_resp.content or "").strip()
            from app.schemas.research_v2 import AgentOpinion

            salvaged_opinions: dict[str, AgentOpinion] = {}
            if prior_bull:
                salvaged_opinions["bull"] = AgentOpinion(
                    role="bull", stance="bullish", reasoning=prior_bull[:800], confidence=0.6
                )
            if prior_bear:
                salvaged_opinions["bear"] = AgentOpinion(
                    role="bear", stance="bearish", reasoning=prior_bear[:800], confidence=0.6
                )
            for sp_key, sp_info in specialist_briefs.items():
                salvaged_opinions[sp_key] = AgentOpinion(
                    role=sp_key,
                    stance="neutral",
                    reasoning=str(sp_info.get("content") or "")[:600],
                    confidence=0.55,
                )
            report = ResearchReportData(
                symbol=symbol,
                market=market,
                timeframe=timeframe,
                rating="Hold",
                direction="hold",
                confidence=0.55,
                uncertainty=0.45,
                risk_level="medium",
                agent_opinions=salvaged_opinions,
                summary=prose[:1200] if prose else "已完成多智体研判（非标准 JSON 自由文本已保留）。",
                facts=ledger.to_citation_strings()[:8] or [f"{symbol} 多智体研判已完成"],
                model_interpretation=f"模型返回了非严格 JSON 格式文本，已保留完整推演结论（{final_llm_resp.provider}/{final_llm_resp.model}）。",
                trading_implication="请结合上方多空对抗实录与证据账本综合评估入场与止损纪律。",
                risk_warning=prior_bear[:400] if prior_bear else "严格控制单笔仓位与回撤止损。",
                strategy_impact="可基于本次辩论结论在策略工坊进行回测验证。",
                evidence=ledger.to_citation_strings()[:12],
            )
    except Exception as exc:
        cio_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        logger.warning("CIO judge synthesis failed (%s): %s", type(exc).__name__, exc)
        failed_trace = {
            "engine": "tradingagents_v3_native",
            "research_mode": mode,
            "research_horizon": horizon,
            "investment_philosophy": investment_philosophy,
            "skills_applied": [s.name for s in skills],
            "specialists": [sp.name for sp in active_specialists],
            "tool_calls": ledger.to_trace_list(),
            "specialist_briefs": specialist_briefs,
            "debate_transcript": debate_transcript,
            "discovered_picks": [],
            "llm_error": cio_error,
            "total_tokens": total_tokens,
            "total_latency_ms": int((time.monotonic() - run_start) * 1000),
        }
        raise ResearchLLMError(f"上游大模型推理失败：{cio_error}", trace=failed_trace) from exc

    # Guarantee ledger citations are always preserved in report.evidence
    ledger_cites = ledger.to_citation_strings()
    existing_ev = list(report.evidence or [])
    for cite in ledger_cites:
        eid_prefix = cite.split("]", 1)[0] + "]"
        if not any(eid_prefix in str(x) for x in existing_ev):
            existing_ev.append(cite)
    report.evidence = existing_ev[:16]

    orchestration_trace = {
        "engine": "tradingagents_v5_dual_track",
        "research_mode": mode,
        "research_horizon": horizon,
        "research_track": track,
        "research_track_label": track_label,
        "investment_philosophy": investment_philosophy,
        "market_profile": market_profile_label,
        "asset_subtype": asset_subtype,
        "planned_queries": list(planned_queries),
        "routed_tools": list(routed_tools_flat),
        "skills_applied": [s.name for s in skills],
        "specialists": [sp.name for sp in active_specialists],
        "specialist_meta": [
            {"id": sp.name, "label": sp.label, "description": sp.description}
            for sp in active_specialists
        ],
        "tool_calls": ledger.to_trace_list(),
        "specialist_briefs": specialist_briefs,
        "debate_transcript": debate_transcript,
        "discovered_picks": discovered_picks,
        "structured_report": structured_report,
        "market_metrics_panel": market_metrics_panel,
        "llm_error": cio_error,
        "total_tokens": total_tokens,
        "total_latency_ms": int((time.monotonic() - run_start) * 1000),
    }
    return report, final_llm_resp, input_hash, output_hash, orchestration_trace

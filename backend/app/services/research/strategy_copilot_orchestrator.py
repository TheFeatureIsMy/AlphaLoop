"""Strategy Co-Creation Copilot Orchestrator.

Bridges AI Strategy Co-Creation Studio (`/api/canvas/ai-generate`) with AlphaLoop's
Agent Orchestration platform (`AgentProfile` specs, market-aware `SkillSpec`s, and
`ResearchToolRegistry` + `EvidenceLedger`):

1. Always-on lightweight orchestration primitives (zero extra network latency):
   - True multi-turn conversation history (`history`) + context-aware market/symbol resolution.
   - Context-aware prompt validation (never blocks follow-up replies to clarification questions).
   - Automatic mounting of active market Skills from Agent Platform (`a-share-t1`, `us-hk-equity`,
     `crypto-perp`, plus tenant custom skills).
   - Tenant-customized `quant` & `radar_risk` Agent role lenses from `load_effective_agent_specs`.

2. Optional Multi-Agent Collaborative Mode (`use_agent_orchestration=True`):
   - Stage 1 (Parallel Tool Grounding, bounded timeout): runs only when building a fresh strategy
     or when the user asks for live screening / market / manipulation / RAG grounding. Uses
     `ResearchToolRegistry` (`scan_market_leaderboard`, `get_price_and_technicals`,
     `get_manipulation_radar`, `search_rag_knowledge`) and records cited `[E#]` evidence.
   - Stage 2 (Quant Strategy Synthesis): synthesizes a validated `StrategyRuleDSL` v2.5 using
     multi-turn history, mounted Skills, `[E#]` evidence, and explicit engine boundary awareness.
   - Stage 3 (Validation Self-Repair + Risk Audit): automatically attempts one LLM self-repair pass
     if `DSLValidator` reports structural errors, then generates a concise `radar_risk`-informed
     risk review and full orchestration trace (`agents_used`, `skills_mounted`, `evidence`, `risk_review`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.security.secret_redactor import redact_secrets
from app.services.dsl_validator import DSLValidator
from app.services.llm_service import LLMService
from app.services.research.report_builder import _extract_json_text
from app.services.research.spec_loader import (
    AgentSpec,
    SkillSpec,
    load_effective_agent_specs,
    select_skills_for_market,
)
from app.services.research.strategy_drafter import normalize_ai_dsl
from app.services.research.symbol_resolver import infer_market_from_symbol, resolve_symbol_sync
from app.services.research.tool_registry import EvidenceLedger, ResearchToolRegistry

logger = logging.getLogger(__name__)

_NOISE_PROMPTS = {
    "测试", "test", "testing", "hello", "hi", "你好", "您好", "在吗", "试试",
    "随便", "123", "1234", "123456", "aaa", "asdf", "qwer", "ok", "?", "？",
}

_TRADING_HINTS_RE = re.compile(
    r"(买|卖|做多|做空|入场|出场|止损|止盈|轮动|突破|回调|均线|金叉|死叉|放量|缩量|量比|市值|换手|涨停|跌停|成交量|成交额|"
    r"超卖|超买|动量|反转|网格|定投|趋势|震荡|选股|筛选|持仓|仓位|回撤|因子|风控|雷达|操纵|周期|日线|周线|小时|分钟|策略|交易|龙头|小盘|微盘|"
    r"rsi|ema|sma|ma\d+|macd|kdj|atr|boll|bbands|vwap|stop|profit|long|short|buy|sell|breakout|trend|momentum|rebalance|filter|timeframe|screener|"
    r"btc|eth|sol|nvda|aapl|tsla|spy|qqq|a股|美股|港股|沪深|中证|科创|创业|北交所|公链|半导体|新能源|算力|蓝筹|\d{6}\.(?:sh|sz|bj)|\d{5}\.hk|[a-z]{2,6}/usdt)",
    re.IGNORECASE,
)

_SCREENER_INTENT_RE = re.compile(
    r"(选股|筛选|扫描|轮动|榜单|热门|板块|行业|赛道|全市场|小盘|微盘|市值|量比|换手|龙头|篮子|top[\s\-]?\d+|screener|leaderboard)",
    re.IGNORECASE,
)

_LIVE_GROUNDING_RE = re.compile(
    r"(选股|筛选|扫描|量比|市值|换手|榜单|热门|异动|放量|主力|洗盘|庄|反操纵|当前行情|现在|实时|回撤|波动率|最新|板块|行业|轮动|知识库|复盘)",
    re.IGNORECASE,
)

_MARKET_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("a_share", re.compile(r"(a股|沪深|中证|科创|创业板|上证|深证|北交所|大a|涨停|跌停|\d{6}\.(?:sh|sz|bj))", re.IGNORECASE), "510300.SH"),
    ("hk_stock", re.compile(r"(港股|恒生|恒科|\d{5}\.hk)", re.IGNORECASE), "02800.HK"),
    ("us_stock", re.compile(r"(美股|纳斯达克|纳指|标普|道指|nvda|aapl|tsla|msft|spy|qqq|soxx)", re.IGNORECASE), "SPY"),
    ("crypto", re.compile(r"(crypto|加密|币圈|公链|比特币|以太坊|永续|合约|山寨|btc|eth|sol|usdt)", re.IGNORECASE), "BTC/USDT"),
)

_TOOL_TIMEOUT_SECONDS = 4.5
_MAX_HISTORY_MESSAGES = 12


_BASE_SYSTEM_PROMPT = """You are AlphaLoop's Senior Quantitative Strategy Architect collaborating with the tenant's Agent Orchestration desk.
Your ONLY mission is to co-create an executable StrategyRuleDSL JSON object (schema_version "2.5") through helpful multi-turn conversation.

CRITICAL RULES & CAPABILITY BOUNDARIES:
1. NEVER ask dead-end questions like "你是仅筛选还是生成交易策略？" — this studio ALWAYS builds an executable StrategyRuleDSL trading strategy.
2. NEVER hallucinate strategies for meaningless noise / greetings when there is NO prior trading context in the conversation.
   Only set "needs_clarification": true when BOTH the current user message AND the conversation history still lack any actionable market/trading direction.
3. BE ACTION-ORIENTED WHEN USER CONFIRMS OR GIVES PARTIAL CRITERIA:
   - If the conversation already states a market/theme/screening idea (e.g. "量比大于5，市值小于10亿的 A股") and the user confirms ("生成交易策略", "按默认生成", "先出一版"), IMMEDIATELY synthesize a clean, valid v2.5 StrategyRuleDSL draft with sensible defaults (e.g. timeframe "1d", stoploss -0.06 to -0.08, position_pct 0.05–0.1, max_open_trades 3–5) instead of asking another round of questions!
   - If the user mentions static fundamental / screener criteria not natively evaluated by the OHLCV rule interpreter (e.g. market cap < 1B, PE, PB, volume ratio > 5), DO NOT get stuck:
     (a) Explicitly note in "rationale" (and "capability_notes") how those screening criteria are handled (e.g. mapped to dynamic universe / real-time `[E#]` candidate symbols if provided, while volume surge is approximated via `volume` vs `volume_sma` or momentum/RSI rules in DSL v2.5);
     (b) STILL output a valid, backtestable StrategyRuleDSL v2.5 draft using the whitelisted indicators below!
4. Respect all mounted Market Skills (e.g. A-Share T+1, no retail shorting, price limits) and Quant / Risk Agent lenses attached below.
5. Ground symbols, risk parameters, and rationale in real `[E#]` evidence when provided — NEVER invent fake live prices or fake stock codes.

RESPONSE FORMAT (respond ONLY with valid JSON, no markdown fences, no Python):
When clarification is genuinely unavoidable:
{
  "needs_clarification": true,
  "question": "<1-2 concise Chinese sentences asking only for the missing decision, and offering concrete default options>"
}

Otherwise, respond ONLY with this exact JSON envelope:
{
  "needs_clarification": false,
  "strategy_name": "<concise descriptive Chinese strategy title, <= 24 chars>",
  "rationale": "<2-4 concise Chinese sentences explaining: 1) entry/exit & risk design; 2) any `[E#]` evidence used; 3) any approximation made for non-OHLCV screening criteria>",
  "capability_notes": ["<optional short Chinese note if a requested factor like 市值/量比 was approximated or mapped to universe screening>"],
  "dsl": {
    "schema_version": "2.5",
    "timeframe": "1d",
    "symbols": ["BTC/USDT"],
    "entry": { "logic": "AND", "rules": [ { "type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 30 } ] },
    "exit":  { "logic": "AND", "rules": [ { "type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 70 } ] },
    "filters": [],
    "position_sizing": { "position_pct": 0.05 },
    "risk": { "stoploss": -0.05, "max_open_trades": 3, "trailing_stop": false }
  }
}

Allowed indicators: rsi, ema, sma, macd, macd_signal, bb_upper, bb_lower, atr, volume, volume_sma, close, open, high, low.
Allowed rule types:
- indicator_threshold: {"type": "indicator_threshold", "indicator": "...", "params": {"period": 14}, "operator": "<|>|<=|>=|==|!=", "value": 30}
- indicator_cross: {"type": "indicator_cross", "indicator": "close", "params": {}, "cross_indicator": "ema", "cross_params": {"period": 25}, "direction": "crosses_above|crosses_below"}
- Optional filters: {"type": "manipulation_score_filter", "max_score": 0.5, "missing_data_policy": "degrade_to_paper_only"}

Hard DSL Constraints:
- Faithfully reflect EVERY concrete parameter the user mentions across the conversation (timeframe, indicators, stop-loss %, max_open_trades, symbols).
- Preserve resolved multi-market symbols (e.g. BTC/USDT, 300750.SZ, 510300.SH, 00700.HK, NVDA) in "symbols".
- MUST include risk.stoploss (negative float e.g. -0.05), risk.max_open_trades (int >= 1), and position_sizing.position_pct (0 < float <= 1).
"""


@dataclass
class CopilotTurn:
    role: str
    content: str


@dataclass
class CopilotRequest:
    prompt: str
    symbol: str = "AUTO"
    market: str | None = None
    previous_dsl: dict[str, Any] | None = None
    history: list[CopilotTurn] = field(default_factory=list)
    use_agent_orchestration: bool = True
    provider_name: str | None = None
    model_override: str | None = None


def validate_strategy_prompt(
    prompt: str,
    *,
    has_previous_dsl: bool,
    has_history: bool = False,
) -> str | None:
    """Return a clear Chinese error message if the prompt is clearly not a strategy instruction.

    When multi-turn context exists (`has_previous_dsl` or `has_history`), follow-up replies
    such as "生成交易策略" or "按日线默认来" are allowed through so the LLM can interpret them
    in conversation context.
    """
    clean = re.sub(r"\s+", " ", (prompt or "")).strip()
    lower = clean.lower()
    if not clean or re.fullmatch(r"[\d\W_]+", clean):
        return (
            "请输入具体的交易策略描述（例如标的/市场、入场与出场条件、止损偏好），"
            "例如：「BTC 4小时 EMA7 上穿 EMA25 且放量做多，止损 -5%」或「A股半导体板块轮动，RSI<45 分批介入」。"
        )
    if not has_previous_dsl and not has_history:
        if lower in _NOISE_PROMPTS:
            return (
                "请输入具体的交易策略描述（例如标的/市场、入场与出场条件、止损偏好），"
                "例如：「BTC 4小时 EMA7 上穿 EMA25 且放量做多，止损 -5%」或「A股半导体板块轮动，RSI<45 分批介入」。"
            )
        if len(clean) < 6 and not _TRADING_HINTS_RE.search(clean):
            return (
                "当前输入过于简短且未包含明确的交易逻辑（如标的、指标、买卖条件或风控要求）。"
                "请补充你的入场条件、出场条件或选股方向后再生成。"
            )
        if len(clean) < 12 and not _TRADING_HINTS_RE.search(clean):
            return (
                "未识别到明确的量化交易条件（标的/市场、指标或买卖规则）。"
                "请描述至少一条入场或选股逻辑，例如：「美股 NVDA 日线突破 20 日均线买入，跌破止损 -6%」。"
            )
    return None


def _resolve_context_target(req: CopilotRequest) -> tuple[str, str, bool]:
    """Resolve (target_symbol, target_market, is_screener_intent) across current turn + history + previous_dsl."""
    user_texts = [req.prompt.strip()] + [
        t.content.strip() for t in reversed(req.history) if t.role == "user" and t.content.strip()
    ]
    combined_user_text = "\n".join(user_texts)
    is_screener = bool(_SCREENER_INTENT_RE.search(combined_user_text))

    # 1. Explicit market hint from request (excluding "all")
    hint_market = (req.market or "").strip().lower()
    if hint_market in ("", "all", "auto", "macro"):
        hint_market = ""

    # 2. Try deterministic symbol resolution from newest user message backwards
    for text in user_texts:
        res = resolve_symbol_sync(text, hint_market or "all")
        if res:
            return res[0], res[1], is_screener

    # 3. Check explicit market keywords in newest user message backwards (e.g. "A股", "美股", "港股")
    for text in user_texts:
        for mkt, pat, anchor in _MARKET_TEXT_PATTERNS:
            if pat.search(text):
                raw_sym = (req.symbol or "").strip().upper()
                if raw_sym and raw_sym not in ("AUTO", "MACRO", "ALL-MARKET") and infer_market_from_symbol(raw_sym, mkt) == mkt:
                    return raw_sym, mkt, is_screener
                return anchor, mkt, is_screener

    # 4. Inherit from previous_dsl if present
    prev_syms = req.previous_dsl.get("symbols") if isinstance(req.previous_dsl, dict) else None
    if isinstance(prev_syms, list) and prev_syms:
        prev_sym = str(prev_syms[0]).strip().upper()
        if prev_sym and prev_sym not in ("AUTO", "MACRO", "ALL-MARKET"):
            return prev_sym, infer_market_from_symbol(prev_sym, hint_market or "crypto"), is_screener

    # 5. Fallback to explicit request symbol or market anchor
    raw_symbol = (req.symbol or "").strip().upper()
    if raw_symbol and raw_symbol not in ("", "AUTO", "MACRO", "ALL-MARKET"):
        return raw_symbol, infer_market_from_symbol(raw_symbol, hint_market or "crypto"), is_screener

    if hint_market:
        for mkt, _, anchor in _MARKET_TEXT_PATTERNS:
            if mkt == hint_market:
                return anchor, mkt, is_screener

    return "BTC/USDT", "crypto", is_screener


def _should_run_live_grounding(req: CopilotRequest, is_screener: bool) -> bool:
    """Decide whether Stage 1 live tool grounding adds value on this turn."""
    if not req.use_agent_orchestration:
        return False
    has_prev = isinstance(req.previous_dsl, dict) and bool(req.previous_dsl)
    if not has_prev:
        return True
    if is_screener:
        return True
    return bool(_LIVE_GROUNDING_RE.search(req.prompt or ""))


def _extract_candidate_symbols_from_evidence(ledger: EvidenceLedger, market: str) -> list[str]:
    """Pull real screened symbols from Stage 1 leaderboard / industry evidence when available."""
    found: list[str] = []
    for entry in ledger.entries:
        if entry.tool_name not in ("scan_market_leaderboard", "scan_industry_candidates"):
            continue
        data = entry.data or {}
        for key in ("leaderboard", "candidates", "scanner_hits"):
            rows = data.get(key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                sym = str(row.get("symbol") or "").strip().upper()
                if not sym or sym in found:
                    continue
                if market == "a_share" and not sym.endswith((".SH", ".SZ", ".BJ")):
                    continue
                if market == "hk_stock" and not sym.endswith(".HK"):
                    continue
                found.append(sym)
                if len(found) >= 6:
                    return found
    return found


def _build_orchestrated_system_prompt(
    *,
    market: str,
    skills: list[SkillSpec],
    active_agents: list[AgentSpec],
    evidence_lines: list[str],
) -> str:
    sections: list[str] = [_BASE_SYSTEM_PROMPT.strip()]

    if skills:
        skill_blocks = []
        for sk in skills[:4]:
            excerpt = (sk.instructions or "").strip()[:550]
            if excerpt:
                skill_blocks.append(f"### Skill: {sk.name} ({sk.description})\n{excerpt}")
        if skill_blocks:
            sections.append(
                "## Mounted Market & Discipline Skills (from Agent Platform)\n"
                + "\n\n".join(skill_blocks)
            )

    if active_agents:
        agent_blocks = []
        for ag in active_agents:
            brief = (ag.description or "").strip()
            if brief:
                agent_blocks.append(f"- **{ag.label} (`{ag.name}`)**: {brief}")
        if agent_blocks:
            sections.append(
                "## Active Agent Desk Lenses\n"
                "Incorporate the quantitative rigor and risk discipline of these active tenant agents:\n"
                + "\n".join(agent_blocks)
            )

    if evidence_lines:
        sections.append(
            "## Live Grounded Evidence Ledger (`[E#]`)\n"
            "Real-time observations gathered by Agent Tools for this request. Cite relevant `[E#]` IDs in `rationale`:\n"
            + "\n".join(evidence_lines)
        )

    sections.append(f"## Resolved Target Market Scope\nPrimary market: `{market}`.")
    return "\n\n".join(sections)


def _build_risk_review(
    *,
    dsl: dict[str, Any],
    market: str,
    ledger: EvidenceLedger,
    radar_agent: AgentSpec | None,
) -> list[str]:
    """Deterministic + radar_risk-aligned risk audit notes attached to the generated blueprint."""
    notes: list[str] = []
    risk = dsl.get("risk") if isinstance(dsl.get("risk"), dict) else {}
    sizing = dsl.get("position_sizing") if isinstance(dsl.get("position_sizing"), dict) else {}
    filters = dsl.get("filters") if isinstance(dsl.get("filters"), list) else []

    sl = risk.get("stoploss")
    if isinstance(sl, (int, float)):
        if sl < -0.15:
            notes.append(f"当前硬止损 {sl * 100:.0f}% 偏宽，建议收紧至 -6% ~ -12% 以防极端回撤。")
        elif sl > -0.025:
            notes.append(f"当前硬止损 {sl * 100:.1f}% 较紧，高波动标的容易被日内插针扫损。")

    pct = sizing.get("position_pct")
    if isinstance(pct, (int, float)) and pct > 0.25:
        notes.append(f"单笔仓位 {pct * 100:.0f}% 偏重，建议分散至 5%–15% 并控制并发持仓数。")

    has_manip_filter = any(
        isinstance(f, dict) and f.get("type") == "manipulation_score_filter" for f in filters
    )
    if radar_agent and radar_agent.enabled and not has_manip_filter:
        # Check if manipulation radar evidence flagged elevated risk
        elevated = False
        for e in ledger.entries:
            if e.tool_name == "get_manipulation_radar":
                score = (e.data or {}).get("risk_score")
                if isinstance(score, (int, float)) and score >= 45:
                    elevated = True
        if elevated:
            notes.append("反操纵雷达检测到该标的近期存在异常拉砸/派发风险，强烈建议添加「反操纵雷达过滤」。")
        else:
            notes.append("可一键叠加「反操纵雷达过滤」以回避一日游拉高派发与流动性陷阱。")

    if market == "a_share":
        notes.append("已挂载 A 股 T+1 纪律：当日买入次日可卖，注意规避尾盘追高与 ±10%/±20% 涨跌停流动性锁死。")

    return notes[:3]


async def _gather_live_evidence(
    *,
    db: Session | None,
    tenant_id: int | None,
    req: CopilotRequest,
    target_symbol: str,
    target_market: str,
    is_screener: bool,
    quant_agent: AgentSpec | None,
    radar_agent: AgentSpec | None,
) -> tuple[EvidenceLedger, list[str]]:
    """Stage 1: Parallel bounded-timeout tool grounding via ResearchToolRegistry."""
    ledger = EvidenceLedger()
    if db is None:
        return ledger, []

    registry = ResearchToolRegistry(db, tenant_id=tenant_id, ledger=ledger)
    tasks: list[tuple[str, str, dict[str, Any]]] = []

    quant_enabled = quant_agent is None or quant_agent.enabled
    radar_enabled = radar_agent is None or radar_agent.enabled

    if is_screener:
        if quant_enabled:
            tasks.append((
                "quant",
                "scan_market_leaderboard",
                {"market": target_market, "board_type": "active", "limit": 6},
            ))
    else:
        if quant_enabled:
            tasks.append((
                "quant",
                "get_price_and_technicals",
                {"symbol": target_symbol, "timeframe": "1d"},
            ))
        if radar_enabled:
            tasks.append((
                "radar_risk",
                "get_manipulation_radar",
                {"symbol": target_symbol, "market": target_market},
            ))

    # Always check tenant RAG trading discipline if available (fast local DB BM25 search)
    tasks.append((
        "radar_risk" if radar_enabled else "quant",
        "search_rag_knowledge",
        {"query": req.prompt[:120], "limit": 2},
    ))

    async def _run_one(agent_name: str, tool_name: str, args: dict[str, Any]) -> None:
        try:
            await asyncio.wait_for(
                registry.execute(tool_name, args, agent=agent_name),
                timeout=_TOOL_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.debug("[strategy-copilot] Tool %s timed out after %.1fs", tool_name, _TOOL_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.debug("[strategy-copilot] Tool %s failed: %s", tool_name, exc)

    await asyncio.gather(*(_run_one(ag, tn, args) for ag, tn, args in tasks))

    # Build compact, high-signal evidence lines for the LLM
    lines: list[str] = []
    for entry in ledger.entries:
        if (entry.data or {}).get("status") == "error":
            continue
        if entry.tool_name == "search_rag_knowledge":
            hits = (entry.data or {}).get("hits") or (entry.data or {}).get("documents") or []
            if not hits:
                continue
        lines.append(f"[{entry.evidence_id}] ({entry.agent}/{entry.tool_name}) {entry.summary}")
    return ledger, lines


async def run_strategy_copilot(
    *,
    req: CopilotRequest,
    llm: LLMService,
    db: Session | None = None,
    tenant_id: int | None = None,
) -> dict[str, Any]:
    """Execute multi-turn Strategy Co-Creation with Agent Platform integration."""
    clean_history = [
        CopilotTurn(role=t.role, content=t.content.strip())
        for t in req.history[-_MAX_HISTORY_MESSAGES:]
        if t.role in ("user", "assistant") and t.content and t.content.strip()
    ]
    has_prev = isinstance(req.previous_dsl, dict) and bool(req.previous_dsl)
    has_history = len(clean_history) > 0

    prompt_err = validate_strategy_prompt(
        req.prompt,
        has_previous_dsl=has_prev,
        has_history=has_history,
    )
    if prompt_err:
        raise HTTPException(status_code=422, detail=prompt_err)

    if isinstance(llm, LLMService) and db is not None:
        try:
            candidates = llm.select_candidates(db, provider_name=req.provider_name or None)
        except Exception:
            candidates = None
        if candidates == []:
            raise HTTPException(
                status_code=503,
                detail="尚未配置可用的 AI 大模型密钥，请前往「设置 → 接入配置」绑定 OpenRouter / PackyAPI / DeepSeek 等模型后再使用 AI 策略共创。",
            )

    target_symbol, target_market, is_screener = _resolve_context_target(req)

    # Load tenant Agent Orchestration specs & Market Skills
    all_agents = load_effective_agent_specs(db=db)
    quant_agent = all_agents.get("quant")
    radar_agent = all_agents.get("radar_risk")
    mounted_agents = [
        ag for ag in (quant_agent, radar_agent) if ag is not None and ag.enabled
    ]
    mounted_skills = select_skills_for_market(
        target_market,
        research_track="tactical_momentum",
        db=db,
        tenant_id=tenant_id,
    )
    # Keep strategy-relevant skills concise (prioritize market-specific + tenant custom skills)
    focused_skills = [
        sk for sk in mounted_skills
        if sk.name not in ("full-analysis", "thesis-review")
    ] or mounted_skills[:2]

    # Stage 1: Optional parallel live grounding via ResearchToolRegistry
    run_grounding = _should_run_live_grounding(req, is_screener)
    ledger = EvidenceLedger()
    evidence_lines: list[str] = []
    if run_grounding:
        ledger, evidence_lines = await _gather_live_evidence(
            db=db,
            tenant_id=tenant_id,
            req=req,
            target_symbol=target_symbol,
            target_market=target_market,
            is_screener=is_screener,
            quant_agent=quant_agent,
            radar_agent=radar_agent,
        )

    screened_symbols = _extract_candidate_symbols_from_evidence(ledger, target_market)
    if is_screener and screened_symbols and target_symbol in ("510300.SH", "02800.HK", "SPY", "BTC/USDT"):
        target_symbol = screened_symbols[0]

    # Stage 2: Build multi-turn messages for Quant Strategy Synthesis
    system_prompt = _build_orchestrated_system_prompt(
        market=target_market,
        skills=focused_skills,
        active_agents=mounted_agents,
        evidence_lines=evidence_lines,
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for turn in clean_history:
        messages.append({"role": turn.role, "content": turn.content})

    context_lines = [
        f"Resolved target market: {target_market}",
        f"Resolved default symbol hint: {target_symbol}",
    ]
    if screened_symbols:
        context_lines.append(f"Screened candidate symbols from live [E#] tools: {', '.join(screened_symbols)}")
    if has_prev:
        context_lines.append(
            f"Existing Strategy Rules to refine:\n{json.dumps(req.previous_dsl, ensure_ascii=False)}"
        )
    context_lines.append(f"Current user instruction:\n{req.prompt.strip()}")
    messages.append({"role": "user", "content": "\n\n".join(context_lines)})

    try:
        resp = await llm.chat(
            messages,
            temperature=0.2,
            max_tokens=4096,
            provider_name=req.provider_name or None,
            model_override=req.model_override or None,
        )
    except RuntimeError as exc:
        msg = redact_secrets(str(exc))
        if "No LLM provider configured" in msg:
            raise HTTPException(
                status_code=503,
                detail="尚未配置可用的 AI 大模型密钥，请前往「设置 → 接入配置」绑定 OpenRouter / PackyAPI / DeepSeek 等模型后再使用 AI 策略共创。",
            )
        logger.warning("[strategy-copilot] LLM runtime error (tenant=%s): %s", tenant_id, msg)
        raise HTTPException(status_code=502, detail=f"AI 大模型调用失败：{msg[:220]}")
    except Exception as exc:
        msg = redact_secrets(str(exc))
        logger.warning("[strategy-copilot] LLM call failed (tenant=%s): %s", tenant_id, msg)
        raise HTTPException(status_code=502, detail=f"AI 大模型调用异常：{msg[:220]}")

    try:
        content = _extract_json_text(resp.content)
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("LLM response is not a JSON object")
    except Exception as exc:
        logger.warning("[strategy-copilot] Invalid JSON from LLM (%s/%s): %s", resp.provider, resp.model, exc)
        raise HTTPException(
            status_code=502,
            detail=f"大模型（{resp.provider} / {resp.model}）返回格式无法解析为策略 JSON，请换更清晰的策略描述或切换模型重试。",
        )

    orchestration_meta: dict[str, Any] = {
        "mode": "agent_copilot" if req.use_agent_orchestration else "fast_direct",
        "market": target_market,
        "agents_used": [
            {"name": ag.name, "label": ag.label, "stage": ag.stage}
            for ag in mounted_agents
        ],
        "skills_mounted": [sk.name for sk in focused_skills],
        "evidence": ledger.to_trace_list(),
        "risk_review": [],
        "capability_notes": [],
        "self_repaired": False,
    }

    if parsed.get("needs_clarification") is True:
        question = str(parsed.get("question") or "").strip() or (
            "你的描述还缺少明确的交易信号或目标市场，请补充想交易的标的、入场条件和止损偏好。"
        )
        return {
            "needs_clarification": True,
            "question": question,
            "dsl": None,
            "valid": False,
            "error_count": 0,
            "warning_count": 0,
            "errors": [],
            "warnings": [],
            "provider": resp.provider,
            "model": resp.model,
            "latency_ms": round(float(resp.latency_ms or 0)),
            "llm_error": None,
            "orchestration": orchestration_meta,
        }

    # Stage 3: Normalize, Validate, Optional 1-pass Self-Repair, and Risk Review
    raw_dsl = parsed.get("dsl") if isinstance(parsed.get("dsl"), dict) else parsed
    rule_dsl = normalize_ai_dsl(raw_dsl, target_symbol, str(raw_dsl.get("timeframe") or "1d"))
    validation = DSLValidator().validate(rule_dsl)

    if not validation.valid and req.use_agent_orchestration:
        err_summary = "; ".join(f"{e.path}: {e.message}" for e in validation.errors[:5])
        repair_messages = messages + [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": (
                    f"DSLValidator rejected the generated DSL with these errors: {err_summary}.\n"
                    "Fix ONLY the invalid fields and return the exact same JSON envelope with a valid StrategyRuleDSL v2.5."
                ),
            },
        ]
        try:
            repair_resp = await llm.chat(
                repair_messages,
                temperature=0.1,
                max_tokens=4096,
                provider_name=req.provider_name or None,
                model_override=req.model_override or None,
            )
            repaired_parsed = json.loads(_extract_json_text(repair_resp.content))
            if isinstance(repaired_parsed, dict):
                repaired_raw = repaired_parsed.get("dsl") if isinstance(repaired_parsed.get("dsl"), dict) else repaired_parsed
                repaired_dsl = normalize_ai_dsl(repaired_raw, target_symbol, str(repaired_raw.get("timeframe") or "1d"))
                repaired_val = DSLValidator().validate(repaired_dsl)
                if repaired_val.valid or repaired_val.error_count < validation.error_count:
                    rule_dsl = repaired_dsl
                    validation = repaired_val
                    parsed = repaired_parsed
                    orchestration_meta["self_repaired"] = True
        except Exception as exc:
            logger.debug("[strategy-copilot] Self-repair skipped: %s", exc)

    cap_notes = [
        str(n).strip()
        for n in (parsed.get("capability_notes") or [])
        if isinstance(n, str) and str(n).strip()
    ][:3]
    orchestration_meta["capability_notes"] = cap_notes
    orchestration_meta["risk_review"] = _build_risk_review(
        dsl=rule_dsl,
        market=target_market,
        ledger=ledger,
        radar_agent=radar_agent,
    )

    return {
        "needs_clarification": False,
        "question": None,
        "suggested_name": str(parsed.get("strategy_name") or "").strip() or None,
        "rationale": str(parsed.get("rationale") or "").strip() or None,
        "dsl": rule_dsl,
        "valid": validation.valid,
        "error_count": validation.error_count,
        "warning_count": validation.warning_count,
        "errors": [
            {"code": e.code, "path": e.path, "message": e.message, "severity": e.severity}
            for e in validation.errors
        ],
        "warnings": [
            {"code": w.code, "path": w.path, "message": w.message, "severity": w.severity}
            for w in validation.warnings
        ],
        "provider": resp.provider,
        "model": resp.model,
        "latency_ms": round(float(resp.latency_ms or 0)),
        "llm_error": None,
        "orchestration": orchestration_meta,
    }

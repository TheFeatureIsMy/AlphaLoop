"""Declarative Markdown spec loader for Research Agents & Skills (TradingAgents 2026 pattern)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

SPECS_ROOT = Path(__file__).resolve().parent / "specs"

BUILTIN_STAGE_MAP: dict[str, str] = {
    "quant": "specialist",
    "news_macro": "specialist",
    "radar_risk": "specialist",
    "financial_analyst": "specialist",
    "field_researcher": "specialist",
    "valuation_moat": "specialist",
    "catalyst_tracer": "specialist",
    "bull_researcher": "bull",
    "bear_devil_advocate": "bear",
    "cio_judge": "judge",
}

BUILTIN_TRACK_MAP: dict[str, str] = {
    "financial_analyst": "fundamental_deep",
    "field_researcher": "fundamental_deep",
    "valuation_moat": "fundamental_deep",
    "quant": "tactical_momentum",
    "catalyst_tracer": "tactical_momentum",
    "radar_risk": "tactical_momentum",
    "bull_researcher": "debate",
    "bear_devil_advocate": "debate",
    "cio_judge": "verdict",
    "news_macro": "legacy",
}

ACTIVE_V5_BUILTIN_NAMES: tuple[str, ...] = (
    "financial_analyst",
    "field_researcher",
    "valuation_moat",
    "quant",
    "catalyst_tracer",
    "radar_risk",
    "bull_researcher",
    "bear_devil_advocate",
    "cio_judge",
)

TOOL_METADATA_CN: dict[str, dict[str, str]] = {
    "get_price_and_technicals": {
        "label": "K 线与确定性指标",
        "desc": "实时拉取 A/港/美/Crypto K 线并计算 EMA/RSI/MACD/回撤/VaR",
    },
    "get_realtime_news": {
        "label": "7×24 实时快讯",
        "desc": "抓取东方财富/财联社中文快讯与 CoinTelegraph 全球加密资讯",
    },
    "get_sentiment_and_onchain": {
        "label": "恐慌指数与链上数据",
        "desc": "读取 Alternative.me 恐慌贪婪指数与 DefiLlama TVL / Mempool 拥堵度",
    },
    "get_manipulation_radar": {
        "label": "反操纵雷达证据",
        "desc": "查询洗盘、假突破、流动性陷阱等历史与实时反操纵取证案例",
    },
    "get_app_signals_and_scanner": {
        "label": "信号中心与全市场扫描",
        "desc": "读取近 7 日多空信号冲突与全市场异动扫描命中记录",
    },
    "get_factor_lab_scores": {
        "label": "Qlib Alpha158 因子库",
        "desc": "计算动量、VWAP 偏离、Hurst 体制与 Alpha158 核心量价因子得分",
    },
    "search_rag_knowledge": {
        "label": "私有 RAG 知识库",
        "desc": "按 Okapi BM25 中英混合检索用户上传的研报、交易纪律与复盘笔记",
    },
    "recall_past_decisions": {
        "label": "历史决策记忆召回",
        "desc": "回顾系统对该标的的历史评级与风险警告，避免重复犯错",
    },
    "scan_industry_candidates": {
        "label": "产业成分股横向扫描",
        "desc": "按产业链/赛道批量拉取成分公司实时估值（PE/PB/ROE/市值）与涨跌幅以挖掘潜力标的",
    },
    "scan_market_leaderboard": {
        "label": "全市场热门榜单掘金",
        "desc": "抓取实时成交活跃榜、异动扫描器命中与反操纵陷阱名单，筛选短期高赔率候选标的",
    },
    "get_crypto_derivatives_and_dex": {
        "label": "加密合约与链上 DEX 深度",
        "desc": "拉取 Binance/OKX 永续资金费率与持仓量，或链上 DexScreener 流动性池、FDV 与买卖笔数",
    },
    "get_equity_fundamentals_and_flow": {
        "label": "股票估值财报与公告",
        "desc": "实时拉取 A/港/美股 PE/PB/ROE/市值/业绩增速、换手率及最新上市公司公告",
    },
    "get_asset_profile_and_news": {
        "label": "标的档案与定向情报",
        "desc": "抓取项目/公司定位、代币流通率/FDV 或所属行业，并定向检索该标的专属催化新闻",
    },
    "get_financial_statements": {
        "label": "多季度财报与主营拆解",
        "desc": "拉取近4-5季营收/归母/扣非增速、毛利率/净利率、ROE、每股经营现金流及分产品/地区营收毛利结构",
    },
    "get_brokerage_consensus": {
        "label": "卖方研报与一致盈利预测",
        "desc": "拉取机构最新个股/行业研报、评级分布及今明两年 EPS/PE 一致预期",
    },
    "fetch_company_official_site": {
        "label": "公司官网与新闻中心直连",
        "desc": "自动识别公司/项目官网域名并直连提取最新官网动态、产品发布、产能与合作信息",
    },
    "web_investigate_search": {
        "label": "自主全网深度调研",
        "desc": "基于动态生成的调研问题，全网检索订单、建厂扩产、销售渠道、产业链价格或短期异动根因（支持 Tavily/博查/Brave）",
    },
}


@dataclass(frozen=True)
class AgentSpec:
    name: str
    label: str
    description: str
    tier: str
    tools: list[str]
    steps: int
    instructions: str
    stage: str = "specialist"
    is_builtin: bool = True
    enabled: bool = True


@dataclass(frozen=True)
class SkillSpec:
    name: str
    description: str
    markets: list[str]
    instructions: str
    tracks: list[str] = field(default_factory=lambda: ["all"])
    enabled: bool = True
    is_builtin: bool = True
    db_id: int | None = None


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"^---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)$", text.strip())
    if not m:
        return {}, text.strip()
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    return meta, m.group(2).strip()


def _parse_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    inner = raw.strip().lstrip("[").rstrip("]")
    return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]


@lru_cache(maxsize=1)
def _load_agent_specs_cached() -> tuple[tuple[str, AgentSpec], ...]:
    agents_dir = SPECS_ROOT / "agents"
    specs: list[tuple[str, AgentSpec]] = []
    if not agents_dir.is_dir():
        return ()
    for md in sorted(agents_dir.glob("*.md")):
        meta, body = _parse_frontmatter(md.read_text(encoding="utf-8"))
        name = meta.get("name") or md.stem
        specs.append((
            name,
            AgentSpec(
                name=name,
                label=meta.get("label") or name,
                description=meta.get("description") or "",
                tier=meta.get("tier") or "fast",
                tools=_parse_list(meta.get("tools")),
                steps=max(1, int(meta.get("steps") or "4")),
                instructions=body,
                stage=BUILTIN_STAGE_MAP.get(name, "specialist"),
                is_builtin=True,
                enabled=True,
            ),
        ))
    return tuple(specs)


def load_agent_specs() -> dict[str, AgentSpec]:
    return dict(_load_agent_specs_cached())


def load_effective_agent_specs(db: Any | None = None) -> dict[str, AgentSpec]:
    """Load builtin Markdown specs overlaid with tenant-editable AgentProfile rows from DB.

    - Builtin roles customized in DB inherit updated prompt / tools / steps / tier / paused state.
    - Custom active agents in DB (`kind` in specialist/bull/bear/judge/research) are merged in.
    - When `db` is None or table has no matching rows, returns the default Markdown specs unchanged.
    """
    specs = load_agent_specs()
    if db is None:
        return specs
    try:
        from app.models.agent_signal import AgentProfile

        rows = (
            db.query(AgentProfile)
            .filter(AgentProfile.status != "archived")
            .order_by(AgentProfile.id.asc())
            .all()
        )
    except Exception:
        return specs

    for row in rows:
        name = (row.name or "").strip()
        if not name or name == "AI Research Committee":
            continue
        enabled = row.status == "active"
        if name in specs:
            base = specs[name]
            tools = list(row.allowed_tools) if isinstance(row.allowed_tools, list) and row.allowed_tools else base.tools
            tier = (row.model or "").strip() or base.tier
            db_prompt = (row.system_prompt or "").strip()
            # Built-in specs upgrade across releases (e.g. V4 institutional report schema).
            # If a DB row holds an older auto-seeded built-in prompt (missing V4 schema for cio_judge,
            # or legacy boilerplate for specialists), prefer the upgraded file spec so users automatically
            # receive V4 capabilities without losing custom user edits.
            legacy_seeded_prefixes = (
                "You are the Chief Investment Officer (CIO) & Risk Judge of AlphaLoop Investment Committee.",
                "You are AlphaLoop's Senior Quantitative & Market Structure Analyst.",
                "You are the Quantitative & Market Structure Analyst on the AlphaLoop",
                "You are AlphaLoop's News, Macro & Catalyst Intelligence Analyst.",
                "You are the News, Macro & Sentiment Analyst on the AlphaLoop",
                "You are AlphaLoop's Risk, Manipulation Radar & Signal Audit Officer.",
                "You are the Risk & Anti-Manipulation Officer on the AlphaLoop",
                "You are the Bull Researcher on the AlphaLoop Investment Committee.\nBuild the strongest, most disciplined bullish/entry thesis",
                "You are the Bear Researcher & Devil's Advocate on the AlphaLoop Investment Committee (applying TradingAgents",
            )
            is_stale_builtin = (
                not db_prompt
                or any(db_prompt.startswith(p) for p in legacy_seeded_prefixes)
                or (name == "cio_judge" and ("verdict_headline" not in db_prompt or "earnings_forecast" not in db_prompt))
                or (name == "radar_risk" and "stabilization_status" not in db_prompt)
                or (name in ("bull_researcher", "bear_devil_advocate") and "Track A" not in db_prompt)
            )
            instructions = base.instructions if is_stale_builtin else db_prompt
            steps = max(1, min(int(row.max_turns or base.steps), 12))
            specs[name] = AgentSpec(
                name=base.name,
                label=base.label,
                description=(row.description or "").strip() or base.description,
                tier=tier,
                tools=tools,
                steps=steps,
                instructions=instructions,
                stage=BUILTIN_STAGE_MAP.get(name, base.stage),
                is_builtin=True,
                enabled=enabled,
            )
        elif enabled and row.kind in ("specialist", "research", "hunter", "bull", "bear", "judge"):
            # Only inject custom agents that have actual instructions or tool bindings
            has_prompt = bool((row.system_prompt or "").strip())
            tools = list(row.allowed_tools) if isinstance(row.allowed_tools, list) else []
            if not has_prompt and not tools:
                continue
            stage = row.kind if row.kind in ("specialist", "bull", "bear", "judge") else "specialist"
            specs[name] = AgentSpec(
                name=name,
                label=name,
                description=(row.description or "").strip() or f"自定义 {stage} Agent",
                tier=(row.model or "").strip() or "fast",
                tools=tools or ["get_price_and_technicals", "get_realtime_news"],
                steps=max(1, min(int(row.max_turns or 4), 12)),
                instructions=(row.system_prompt or "").strip()
                or f"你是 {name}，请基于已授权工具采集真实证据并输出结构化中文分析。",
                stage=stage,
                is_builtin=False,
                enabled=True,
            )
    return specs


@lru_cache(maxsize=1)
def _load_skill_specs_cached() -> tuple[tuple[str, SkillSpec], ...]:
    skills_dir = SPECS_ROOT / "skills"
    specs: list[tuple[str, SkillSpec]] = []
    if not skills_dir.is_dir():
        return ()
    for md in sorted(skills_dir.glob("*/SKILL.md")):
        meta, body = _parse_frontmatter(md.read_text(encoding="utf-8"))
        name = meta.get("name") or md.parent.name
        default_tracks = (
            ["fundamental_deep"]
            if name == "earnings-channel-check"
            else ["tactical_momentum"]
            if name == "short-term-catalyst-radar"
            else ["all"]
        )
        specs.append((
            name,
            SkillSpec(
                name=name,
                description=meta.get("description") or "",
                markets=_parse_list(meta.get("markets")) or ["all"],
                instructions=body,
                tracks=_parse_list(meta.get("tracks")) or default_tracks,
                enabled=True,
                is_builtin=True,
                db_id=None,
            ),
        ))
    return tuple(specs)


def load_skill_specs() -> dict[str, SkillSpec]:
    return dict(_load_skill_specs_cached())


def load_effective_skill_specs(db: Any | None = None, tenant_id: int | None = None) -> dict[str, SkillSpec]:
    """Overlay tenant-configured DB ResearchSkill rows onto built-in SKILL.md definitions."""
    specs = load_skill_specs()
    if db is None:
        return specs
    try:
        from app.models.research_extensions import ResearchSkill

        q = db.query(ResearchSkill)
        if tenant_id is not None:
            q = q.filter((ResearchSkill.tenant_id == tenant_id) | (ResearchSkill.tenant_id.is_(None)))
        rows = q.order_by(ResearchSkill.id.asc()).all()
    except Exception:
        return specs

    for row in rows:
        name = (row.name or "").strip()
        if not name:
            continue
        is_builtin = name in specs
        specs[name] = SkillSpec(
            name=name,
            description=(row.description or "").strip() or (specs[name].description if is_builtin else ""),
            markets=list(row.markets) if isinstance(row.markets, list) and row.markets else ["all"],
            instructions=(row.instructions or "").strip() or (specs[name].instructions if is_builtin else ""),
            tracks=list(row.tracks) if isinstance(row.tracks, list) and row.tracks else ["all"],
            enabled=bool(row.enabled),
            is_builtin=is_builtin,
            db_id=row.id,
        )
    return specs


def select_skills_for_market(
    market: str,
    asset_subtype: str | None = None,
    research_track: str | None = None,
    db: Any | None = None,
    tenant_id: int | None = None,
) -> list[SkillSpec]:
    """Return applicable enabled Research Skills (built-in + tenant DB overrides/customs)."""
    all_skills = load_effective_skill_specs(db=db, tenant_id=tenant_id)
    mkt = (market or "crypto").strip().lower()
    sub = (asset_subtype or "").strip().lower()
    track = (research_track or "").strip().lower()
    selected: list[SkillSpec] = []

    def _track_matches(sk: SkillSpec) -> bool:
        tr = [str(t).lower() for t in (sk.tracks or ["all"])]
        return "all" in tr or (bool(track) and track in tr)

    def _market_matches(sk: SkillSpec) -> bool:
        ms = [str(m).lower() for m in (sk.markets or ["all"])]
        if "all" in ms:
            return True
        if sub and sub in ms:
            return True
        return mkt in ms

    for name in ("full-analysis", "thesis-review", "earnings-channel-check", "short-term-catalyst-radar", "crypto-dex-token"):
        sk = all_skills.get(name)
        if sk and sk.enabled and _track_matches(sk) and _market_matches(sk):
            selected.append(sk)

    for skill in all_skills.values():
        if skill in selected or not skill.enabled:
            continue
        if _track_matches(skill) and _market_matches(skill):
            selected.append(skill)
    return selected

"""Research Report Exporter & Renderer (Markdown + Page-Matched Styled HTML).

Generates:
1. Rich canonical Markdown (`build_research_markdown`) for Knowledge Base BM25 indexing,
   Markdown preview, and `.md` export.
2. Self-contained styled HTML (`build_research_html`) matching AlphaLoop's in-page
   `ResearchReportShowcase` VOLT editorial design (hero verdict pill, KPI strip,
   earnings forecast cards, momentum diagnosis grid, horizontal price ruler & trade plan,
   scenario matrix, discovered picks, multi-agent opinions, bull/bear debate, `[E#]` citations).
3. Safe Markdown-to-HTML fallback (`render_markdown_to_styled_html`) for general KB Markdown
   notes or archived reports whose original `AIResearchRun` was deleted.
"""
from __future__ import annotations

import html
import re
from typing import Any

from app.models.research import AIResearchRun
from app.models.research_v2 import ResearchReport as ResearchReportModel

_RATING_LABELS: dict[str, tuple[str, str]] = {
    "buy": ("买入做多", "bull"),
    "overweight": ("偏多增持", "bull"),
    "hold": ("观望持有", "warn"),
    "underweight": ("偏空减持", "bear"),
    "sell": ("卖出避险", "bear"),
}

_RISK_LABELS: dict[str, tuple[str, str]] = {
    "low": ("低风险", "bull"),
    "medium": ("中风险", "warn"),
    "high": ("高风险", "bear"),
    "extreme": ("极高风险", "bear"),
}

_MARKET_LABELS: dict[str, str] = {
    "a_share": "A 股",
    "hk_stock": "港股",
    "us_stock": "美股",
    "crypto": "Crypto",
    "macro": "宏观/主题",
    "all": "全市场",
}


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _format_cited_html(text: str) -> str:
    """Escape text and highlight `[E#]` citation markers as terminal pills."""
    escaped = _esc(text)
    escaped = re.sub(
        r"\[(E\d+)\]",
        r'<span class="cite-pill">\1</span>',
        escaped,
    )
    return escaped.replace("\n", "<br/>")


def _extract_trace_and_structured(
    run: AIResearchRun,
    report: ResearchReportModel | None,
) -> dict[str, Any]:
    cfg = run.runtime_config if isinstance(run.runtime_config, dict) else {}
    trace = cfg.get("orchestration_trace") if isinstance(cfg.get("orchestration_trace"), dict) else {}
    structured = trace.get("structured_report") if isinstance(trace.get("structured_report"), dict) else {}
    metrics_panel = trace.get("metrics_panel") if isinstance(trace.get("metrics_panel"), dict) else {}
    live_stage = cfg.get("live_stage") if isinstance(cfg.get("live_stage"), dict) else {}
    snapshot = live_stage.get("market_snapshot") if isinstance(live_stage.get("market_snapshot"), dict) else None
    if snapshot is None and isinstance(trace.get("market_snapshot"), dict):
        snapshot = trace.get("market_snapshot")

    rating = (report.rating if report else None) or run.rating or "Hold"
    direction = (report.direction if report else None) or "hold"
    conf_raw = float(report.confidence if report else (run.confidence or 0.0))
    conf_pct = round(conf_raw * 100) if conf_raw <= 1.0 else round(conf_raw)
    uncert_raw = float(report.uncertainty if report else 0.5)
    uncert_pct = round(uncert_raw * 100) if uncert_raw <= 1.0 else round(uncert_raw)
    risk_level = (report.risk_level if report else None) or "medium"

    return {
        "cfg": cfg,
        "trace": trace,
        "structured": structured,
        "metrics_panel": metrics_panel,
        "snapshot": snapshot,
        "user_prompt": str(cfg.get("user_prompt") or "").strip(),
        "date_str": str(run.analysis_date or ""),
        "model": str(cfg.get("llm_model") or cfg.get("llm_provider") or run.provider or "LLM"),
        "timeframe": str(cfg.get("timeframe") or (report.timeframe if report else "1d") or "1d"),
        "market_label": str(
            trace.get("market_profile")
            or _MARKET_LABELS.get((run.asset_type or "").lower(), run.asset_type or "全市场")
        ),
        "rating": rating,
        "direction": direction,
        "conf_pct": conf_pct,
        "uncert_pct": uncert_pct,
        "risk_level": risk_level,
        "summary": str((report.summary if report else run.final_decision) or "").strip(),
        "facts": list(report.facts or []) if report else [],
        "agent_opinions": dict(report.agent_opinions or {}) if report else {},
        "trading_implication": str((report.trading_implication if report else "") or "").strip(),
        "risk_warning": str((report.risk_warning if report else "") or "").strip(),
        "evidence": list(report.evidence or []) if report else [],
        "debate_transcript": list(trace.get("debate_transcript") or [])
        if isinstance(trace.get("debate_transcript"), list)
        else [],
        "tool_calls": list(trace.get("tool_calls") or [])
        if isinstance(trace.get("tool_calls"), list)
        else [],
        "discovered_picks": list(trace.get("discovered_picks") or [])
        if isinstance(trace.get("discovered_picks"), list)
        else [],
    }


def build_research_markdown(
    run: AIResearchRun,
    report: ResearchReportModel | None,
) -> str:
    """Build complete structured Markdown matching all ResearchReportShowcase sections."""
    ctx = _extract_trace_and_structured(run, report)
    structured = ctx["structured"]
    rating_zh, _ = _RATING_LABELS.get(ctx["rating"].lower(), (ctx["rating"], "warn"))
    risk_zh, _ = _RISK_LABELS.get(ctx["risk_level"].lower(), (ctx["risk_level"], "warn"))

    title = ctx["user_prompt"] or f"{run.symbol} 深度投研报告"
    lines: list[str] = [
        f"# {title}",
        "",
        f"> **标的**：`{run.symbol}` · **市场**：{ctx['market_label']} · **周期**：`{ctx['timeframe']}` · **日期**：{ctx['date_str']} · **编号**：`#{run.id}` · **模型**：`{ctx['model']}`",
        "",
        "| 评级 | 方向 | 研究置信度 | 不确定性 | 风险等级 |",
        "| --- | --- | --- | --- | --- |",
        f"| **{rating_zh} ({ctx['rating']})** | `{ctx['direction']}` | **{ctx['conf_pct']}%** | {ctx['uncert_pct']}% | {risk_zh} |",
        "",
    ]

    if structured.get("verdict_headline"):
        lines.extend([f"## {structured['verdict_headline']}", ""])

    if structured.get("asset_overview"):
        lines.extend([f"> **标的速览**：{structured['asset_overview']}", ""])

    lines.extend(["## 核心结论", "", ctx["summary"] or "暂无结论", ""])

    # Track A: Earnings Forecast
    ef = structured.get("earnings_forecast")
    if isinstance(ef, dict) and any(ef.get(k) for k in ("revenue_outlook", "margin_outlook", "profit_outlook")):
        q_label = f" ({ef['next_quarter_label']})" if ef.get("next_quarter_label") else ""
        bias = f" · **{ef['beat_miss_bias']}**" if ef.get("beat_miss_bias") else ""
        lines.extend([f"## 下一季度财报前瞻与业绩推演{q_label}{bias}", ""])
        if ef.get("revenue_outlook"):
            lines.append(f"- **下季营收推演**：{ef['revenue_outlook']}")
        if ef.get("margin_outlook"):
            lines.append(f"- **毛利率与成本趋势**：{ef['margin_outlook']}")
        if ef.get("profit_outlook"):
            lines.append(f"- **归母净利与盈利质量**：{ef['profit_outlook']}")
        if isinstance(ef.get("key_leading_indicators"), list) and ef["key_leading_indicators"]:
            lines.append(f"- **先行指标**：{'；'.join(str(x) for x in ef['key_leading_indicators'])}")
        if ef.get("watch_triggers"):
            lines.append(f"- **高频跟踪点**：{ef['watch_triggers']}")
        lines.append("")

    # Track B: Momentum & Manipulation Diagnosis
    md = structured.get("momentum_diagnosis")
    if isinstance(md, dict) and any(
        md.get(k) for k in ("move_root_cause", "manipulation_verdict", "rally_runway", "selloff_stabilization")
    ):
        phase = f" · 当前阶段：{md['lifecycle_phase']}" if md.get("lifecycle_phase") else ""
        lines.extend([f"## 涨跌根因溯源 · K线识庄 · 续航与止跌判定{phase}", ""])
        if md.get("move_root_cause"):
            lines.append(f"- **涨跌真实根因**：{md['move_root_cause']}")
        if md.get("manipulation_verdict"):
            lines.append(f"- **历史 K 线识庄审计**：{md['manipulation_verdict']}")
        if md.get("rally_runway"):
            lines.append(f"- **续航评估**：{md['rally_runway']}")
        if md.get("selloff_stabilization"):
            lines.append(f"- **止跌确认**：{md['selloff_stabilization']}")
        lines.append("")

    # Trade Plan
    tp = structured.get("trade_plan")
    if isinstance(tp, dict) and any(tp.get(k) for k in ("entry_zone", "stop_loss", "take_profit_1")):
        lines.extend(["## 可执行交易计划与价位标尺", ""])
        lines.append("| 维度 | 计划参数 |")
        lines.append("| --- | --- |")
        if tp.get("bias"):
            lines.append(f"| 交易偏向 | {tp['bias']} |")
        if tp.get("entry_zone"):
            lines.append(f"| 观察入场区 | {tp['entry_zone']} |")
        if tp.get("stop_loss"):
            lines.append(f"| 硬止损位 | {tp['stop_loss']} |")
        if tp.get("take_profit_1"):
            lines.append(f"| 目标位 1 | {tp['take_profit_1']} |")
        if tp.get("take_profit_2"):
            lines.append(f"| 目标位 2 | {tp['take_profit_2']} |")
        if tp.get("risk_reward"):
            lines.append(f"| 盈亏比 | {tp['risk_reward']} |")
        if tp.get("position_pct"):
            lines.append(f"| 建议仓位 | {tp['position_pct']} |")
        if tp.get("invalidation_rule"):
            lines.append(f"| 逻辑失效条件 | {tp['invalidation_rule']} |")
        lines.append("")

    # Scenarios
    scenarios = structured.get("scenarios")
    if isinstance(scenarios, list) and scenarios:
        lines.extend(["## 情景推演矩阵", ""])
        for sc in scenarios[:4]:
            if isinstance(sc, dict):
                lbl = sc.get("label") or sc.get("type") or "情景"
                prob = f" ({sc['probability_pct']}%)" if sc.get("probability_pct") is not None else ""
                trg = sc.get("trigger") or ""
                tgt = sc.get("target_range") or ""
                lines.append(f"- **{lbl}{prob}**：触发条件 {trg}；目标区间 {tgt}")
        lines.append("")

    # Discovered Picks
    if ctx["discovered_picks"]:
        lines.extend(["## 挖掘候选标的清单", ""])
        for pick in ctx["discovered_picks"][:8]:
            if isinstance(pick, dict) and pick.get("symbol"):
                name = f" {pick['name']}" if pick.get("name") else ""
                role = f"（{pick['role_in_chain']}）" if pick.get("role_in_chain") else ""
                thesis = pick.get("thesis") or ""
                risk_t = f"；风险：{pick['risk']}" if pick.get("risk") else ""
                lines.append(f"- **`{pick['symbol']}`{name}**{role}：{thesis}{risk_t}")
        lines.append("")

    if ctx["facts"]:
        lines.extend(["## 关键事实锚点", ""])
        for f in ctx["facts"][:15]:
            lines.append(f"- {f}")
        lines.append("")

    if ctx["agent_opinions"]:
        lines.extend(["## 多智体分席观点", ""])
        for role, op in ctx["agent_opinions"].items():
            if isinstance(op, dict):
                stance = op.get("stance", "neutral")
                reasoning = str(op.get("reasoning") or "").strip()
                if reasoning:
                    lines.append(f"### {role} (`{stance}`)")
                    lines.append(reasoning)
                    lines.append("")

    if ctx["trading_implication"]:
        lines.extend(["## 交易与操作含义", "", ctx["trading_implication"], ""])

    if ctx["risk_warning"]:
        lines.extend(["## 风控警示", "", f"> {ctx['risk_warning']}", ""])

    if ctx["debate_transcript"]:
        lines.extend(["## 多空对抗实录", ""])
        for entry in ctx["debate_transcript"][:8]:
            if isinstance(entry, dict) and entry.get("content"):
                lines.append(
                    f"### 第 {entry.get('round', 1)} 轮 · {entry.get('label') or entry.get('speaker')}"
                )
                lines.append(str(entry["content"]).strip())
                lines.append("")

    if ctx["evidence"]:
        lines.extend(["## 证据溯源", ""])
        for ev in ctx["evidence"][:16]:
            lines.append(f"- {ev}")
        lines.append("")

    return "\n".join(lines).strip()


def _theme_css(theme: str = "dark") -> str:
    is_light = (theme or "dark").strip().lower() == "light"
    vars_block = (
        """
        --bg: #f8fafc;
        --card: #ffffff;
        --surface: #f1f5f9;
        --surface-2: #e2e8f0;
        --border: rgba(15, 23, 42, 0.10);
        --text: #0f172a;
        --text-2: #334155;
        --text-3: #64748b;
        --accent: #4f46e5;
        --accent-soft: rgba(79, 70, 229, 0.10);
        --accent-text: #4338ca;
        --bull: #059669;
        --bull-soft: rgba(5, 150, 105, 0.12);
        --bear: #dc2626;
        --bear-soft: rgba(220, 38, 38, 0.11);
        --warn: #d97706;
        --warn-soft: rgba(217, 119, 6, 0.12);
        """
        if is_light
        else """
        --bg: #0b0d12;
        --card: #12151d;
        --surface: #181c26;
        --surface-2: #232938;
        --border: rgba(255, 255, 255, 0.085);
        --text: #f3f5f8;
        --text-2: #b4bccb;
        --text-3: #7c8596;
        --accent: #c8ff2e;
        --accent-soft: rgba(200, 255, 46, 0.12);
        --accent-text: #d7ff62;
        --bull: #00d084;
        --bull-soft: rgba(0, 208, 132, 0.14);
        --bear: #ff5a6e;
        --bear-soft: rgba(255, 90, 110, 0.14);
        --warn: #f5b841;
        --warn-soft: rgba(245, 184, 65, 0.14);
        """
    )
    return f"""
    :root {{ {vars_block} }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 28px 24px 48px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Inter", "Segoe UI", sans-serif;
      font-size: 14px;
      line-height: 1.72;
      -webkit-font-smoothing: antialiased;
    }}
    .report-shell {{ max-width: 880px; margin: 0 auto; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .topbar {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; padding-bottom: 14px; border-bottom: 1px solid var(--border); margin-bottom: 20px;
    }}
    .topbar-left {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
    .chip {{
      display: inline-flex; align-items: center; gap: 5px;
      padding: 3px 9px; border-radius: 7px; font-size: 11.5px; font-weight: 600;
      border: 1px solid var(--border); background: var(--surface); color: var(--text-2);
    }}
    .chip-accent {{ border-color: transparent; background: var(--accent-soft); color: var(--accent-text); }}
    .pill {{
      display: inline-flex; align-items: center; gap: 6px; padding: 4px 12px;
      border-radius: 999px; font-size: 12.5px; font-weight: 700;
    }}
    .pill-bull {{ background: var(--bull-soft); color: var(--bull); }}
    .pill-bear {{ background: var(--bear-soft); color: var(--bear); }}
    .pill-warn {{ background: var(--warn-soft); color: var(--warn); }}
    h1 {{ font-size: 24px; line-height: 1.32; letter-spacing: -0.02em; margin: 0 0 18px; font-weight: 800; }}
    h2 {{ font-size: 17px; line-height: 1.35; letter-spacing: -0.01em; margin: 0 0 12px; font-weight: 700; color: var(--text); }}
    h3 {{ font-size: 14px; margin: 14px 0 6px; font-weight: 700; color: var(--text); }}
    p {{ margin: 0 0 12px; color: var(--text-2); }}
    .verdict-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 14px; }}
    .overview-box {{
      border: 1px solid rgba(200, 255, 46, 0.25); background: var(--accent-soft);
      border-radius: 12px; padding: 12px 15px; margin: 14px 0; color: var(--text); font-size: 13.5px;
    }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(125px, 1fr));
      gap: 14px; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border);
      padding: 16px 0; margin: 18px 0 24px;
    }}
    .kpi-label {{ font-size: 11.5px; color: var(--text-3); }}
    .kpi-value {{ font-size: 17px; font-weight: 700; margin-top: 2px; color: var(--text); }}
    .text-bull {{ color: var(--bull) !important; }}
    .text-bear {{ color: var(--bear) !important; }}
    .text-warn {{ color: var(--warn) !important; }}
    .text-accent {{ color: var(--accent-text) !important; }}
    .card {{
      background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; padding: 18px 20px; margin-bottom: 18px;
    }}
    .card-accent {{
      border-color: rgba(200, 255, 46, 0.26);
      background: linear-gradient(135deg, var(--accent-soft) 0%, var(--card) 55%);
    }}
    .card-warn {{ border-color: rgba(245, 184, 65, 0.32); }}
    .card-bear {{ border-color: rgba(255, 90, 110, 0.32); background: var(--bear-soft); }}
    .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }}
    .grid-3 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }}
    .grid-4 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 10px; }}
    .subcard {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 10px; padding: 12px 14px;
    }}
    .subcard-title {{ font-size: 11.5px; font-weight: 700; color: var(--accent-text); margin-bottom: 6px; }}
    .ruler-wrap {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 10px; padding: 28px 18px 22px; margin-bottom: 14px;
    }}
    .ruler-track {{ position: relative; height: 8px; border-radius: 999px; background: var(--surface-2); }}
    .ruler-dot {{ position: absolute; top: 50%; transform: translate(-50%, -50%); }}
    .ruler-circle {{ width: 12px; height: 12px; border-radius: 999px; border: 2px solid var(--bg); }}
    .ruler-lbl {{
      position: absolute; bottom: 16px; left: 50%; transform: translateX(-50%);
      white-space: nowrap; font-size: 10.5px; font-weight: 700;
    }}
    .ruler-val {{
      position: absolute; top: 14px; left: 50%; transform: translateX(-50%);
      white-space: nowrap; font-size: 10.5px; color: var(--text-2);
    }}
    .cite-pill {{
      display: inline-block; padding: 0 5px; margin: 0 2px; border-radius: 4px;
      background: var(--accent-soft); color: var(--accent-text);
      font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 10.5px; font-weight: 700;
    }}
    ul, ol {{ margin: 0 0 12px; padding-left: 20px; color: var(--text-2); }}
    li {{ margin-bottom: 6px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 13px; }}
    th, td {{ border: 1px solid var(--border); padding: 8px 11px; text-align: left; }}
    th {{ background: var(--surface); color: var(--text); font-weight: 700; }}
    td {{ color: var(--text-2); }}
    blockquote {{
      margin: 12px 0; padding: 10px 14px; border-left: 3px solid var(--accent);
      background: var(--surface); border-radius: 0 10px 10px 0; color: var(--text-2);
    }}
    pre {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
      padding: 12px 14px; overflow-x: auto; font-size: 12px; color: var(--text);
    }}
    code {{
      font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 12px;
      background: var(--surface); padding: 1px 5px; border-radius: 4px;
    }}
    pre code {{ background: transparent; padding: 0; }}
    .footer {{
      margin-top: 28px; padding-top: 14px; border-top: 1px solid var(--border);
      display: flex; justify-content: space-between; font-size: 11.5px; color: var(--text-3);
    }}
    """


def _render_price_ruler_html(tp: dict[str, Any], snapshot: dict[str, Any] | None) -> str:
    try:
        cur = float(tp.get("current_price") or (snapshot.get("last_close") if snapshot else 0) or 0)
        sl = float(tp.get("stop_loss_num") or 0)
        t1 = float(tp.get("take_profit_1_num") or 0)
        t2 = float(tp.get("take_profit_2_num") or 0)
    except (TypeError, ValueError):
        return ""
    pts = []
    if sl > 0:
        pts.append(("硬止损", sl, "var(--bear)", "text-bear"))
    if cur > 0:
        pts.append(("现价", cur, "var(--text)", ""))
    if t1 > 0:
        pts.append(("目标1", t1, "var(--bull)", "text-bull"))
    if t2 > 0:
        pts.append(("目标2", t2, "var(--accent)", "text-accent"))
    if len(pts) < 2:
        return ""
    vals = [p[1] for p in pts]
    min_v = min(vals) * 0.96
    max_v = max(vals) * 1.04
    span = max(max_v - min_v, 1e-9)

    def pct(v: float) -> float:
        return max(5.0, min(95.0, ((v - min_v) / span) * 100.0))

    dots_html = []
    for lbl, val, color, cls in pts:
        v_str = f"{val:.4f}" if val < 1 else f"{val:.2f}"
        dots_html.append(
            f'<div class="ruler-dot" style="left:{pct(val):.2f}%">'
            f'<div class="ruler-circle" style="background:{color}"></div>'
            f'<div class="ruler-lbl mono {cls}">{_esc(lbl)}</div>'
            f'<div class="ruler-val mono">{v_str}</div>'
            f"</div>"
        )
    return f'<div class="ruler-wrap"><div class="ruler-track">{"".join(dots_html)}</div></div>'


def build_research_html(
    run: AIResearchRun,
    report: ResearchReportModel | None,
    *,
    theme: str = "dark",
) -> str:
    """Build standalone styled HTML matching AlphaLoop's ResearchReportShowcase page."""
    ctx = _extract_trace_and_structured(run, report)
    structured = ctx["structured"]
    metrics_panel = ctx["metrics_panel"]
    snapshot = ctx["snapshot"]

    rating_zh, rating_tone = _RATING_LABELS.get(ctx["rating"].lower(), (ctx["rating"], "warn"))
    risk_zh, risk_tone = _RISK_LABELS.get(ctx["risk_level"].lower(), (ctx["risk_level"], "warn"))
    title = ctx["user_prompt"] or f"{run.symbol} 深度投研报告"

    # Build KPI strip
    kpis: list[tuple[str, str, str]] = [
        ("研究置信度", f"{ctx['conf_pct']}%", "text-bull"),
        ("不确定性", f"{ctx['uncert_pct']}%", ""),
    ]
    if isinstance(snapshot, dict) and float(snapshot.get("last_close") or 0) > 0:
        kpis.append(("最新价", str(snapshot["last_close"]), ""))
        chg = float(snapshot.get("change_pct") or 0)
        bars = snapshot.get("bars") or ""
        kpis.append((f"窗口涨跌 ({bars}根)", f"{chg:+.2f}%", "text-bull" if chg >= 0 else "text-bear"))
    perp = metrics_panel.get("perp") if isinstance(metrics_panel.get("perp"), dict) else None
    if perp and perp.get("funding_rate_pct") is not None:
        fr = float(perp["funding_rate_pct"])
        kpis.append(("永续资金费率", f"{fr:+.4f}%", "text-bear" if abs(fr) >= 0.05 else ""))

    kpi_html = "".join(
        f'<div><div class="kpi-label">{_esc(lbl)}</div><div class="kpi-value mono {cls}">{_esc(val)}</div></div>'
        for lbl, val, cls in kpis
    )

    sections: list[str] = []

    # Hero Verdict
    radar = metrics_panel.get("radar") if isinstance(metrics_panel.get("radar"), dict) else None
    radar_badge = ""
    if radar and radar.get("risk_score") is not None:
        rs = float(radar["risk_score"])
        r_cls = "pill-bear" if rs >= 65 else "pill-warn" if rs >= 45 else "pill-bull"
        radar_badge = (
            f'<span class="pill mono {r_cls}">识庄风险 {int(rs)}/100 · '
            f'{_esc(radar.get("stage_label") or "实时评估")}</span>'
        )
    headline_html = f'<h2>{_esc(structured["verdict_headline"])}</h2>' if structured.get("verdict_headline") else ""
    overview_html = (
        f'<div class="overview-box"><span class="chip chip-accent mono" style="margin-right:8px">标的速览</span>'
        f'{_format_cited_html(str(structured["asset_overview"]))}</div>'
        if structured.get("asset_overview")
        else ""
    )
    sections.append(
        f'<section>'
        f'<div class="verdict-row">'
        f'<span class="pill pill-{rating_tone}">{_esc(rating_zh)} · {_esc(ctx["rating"])}</span>'
        f'<span class="mono text-{risk_tone}" style="font-size:12.5px;font-weight:700">{_esc(risk_zh)}</span>'
        f'{radar_badge}'
        f'<span class="mono" style="font-size:12px;color:var(--text-3)">{_esc(ctx["market_label"])}</span>'
        f'</div>'
        f'{headline_html}'
        f'{overview_html}'
        f'<p style="font-size:14.5px;line-height:1.82;color:var(--text-2)">{_format_cited_html(ctx["summary"] or "暂无结论")}</p>'
        f'<div class="kpi-grid">{kpi_html}</div>'
        f'</section>'
    )

    # Track A: Earnings Forecast
    ef = structured.get("earnings_forecast")
    if isinstance(ef, dict) and any(ef.get(k) for k in ("revenue_outlook", "margin_outlook", "profit_outlook")):
        ef_cards = []
        for k, lbl in (
            ("revenue_outlook", "下季营收推演"),
            ("margin_outlook", "毛利率与成本趋势"),
            ("profit_outlook", "归母净利与盈利质量"),
        ):
            if ef.get(k):
                ef_cards.append(
                    f'<div class="subcard"><div class="subcard-title">{lbl}</div>'
                    f'<p style="margin:0;font-size:12.5px;color:var(--text)">{_format_cited_html(str(ef[k]))}</p></div>'
                )
        q_chip = f'<span class="chip mono">{_esc(ef["next_quarter_label"])}</span>' if ef.get("next_quarter_label") else ""
        bias_pill = f'<span class="pill pill-bull mono">{_esc(ef["beat_miss_bias"])}</span>' if ef.get("beat_miss_bias") else ""
        leading_html = ""
        if isinstance(ef.get("key_leading_indicators"), list) and ef["key_leading_indicators"]:
            chips = "".join(
                f'<span class="chip">{_format_cited_html(str(x))}</span>'
                for x in ef["key_leading_indicators"]
            )
            leading_html = f'<div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:6px">{chips}</div>'
        watch_html = (
            f'<p style="margin:12px 0 0;padding-top:10px;border-top:1px solid var(--border);font-size:12.5px">'
            f'<strong style="color:var(--text)">下季财报披露前高频跟踪点：</strong>'
            f'{_format_cited_html(str(ef["watch_triggers"]))}</p>'
            if ef.get("watch_triggers")
            else ""
        )
        sections.append(
            f'<section class="card card-accent">'
            f'<div class="verdict-row" style="justify-content:space-between">'
            f'<div style="display:flex;align-items:center;gap:8px"><h2 style="margin:0">下一季度财报前瞻与业绩推演</h2>{q_chip}</div>'
            f'{bias_pill}</div>'
            f'<div class="grid-3">{"".join(ef_cards)}</div>{leading_html}{watch_html}'
            f'</section>'
        )

    # Track B: Momentum Diagnosis
    md = structured.get("momentum_diagnosis")
    if isinstance(md, dict) and any(
        md.get(k) for k in ("move_root_cause", "manipulation_verdict", "rally_runway", "selloff_stabilization")
    ):
        md_cards = []
        for k, lbl, cls in (
            ("move_root_cause", "推动大幅涨跌的真实根因", "text-accent"),
            ("manipulation_verdict", "历史 K 线识庄与操纵审计", "text-warn"),
            ("rally_runway", "还能推动上涨多久（续航评估）", "text-bull"),
            ("selloff_stabilization", "下跌是否已经止住（止跌确认）", ""),
        ):
            if md.get(k):
                md_cards.append(
                    f'<div class="subcard"><div class="subcard-title {cls}">{lbl}</div>'
                    f'<p style="margin:0;font-size:12.5px;color:var(--text)">{_format_cited_html(str(md[k]))}</p></div>'
                )
        phase_chip = f'<span class="chip chip-accent mono">当前阶段：{_esc(md["lifecycle_phase"])}</span>' if md.get("lifecycle_phase") else ""
        sections.append(
            f'<section class="card">'
            f'<div class="verdict-row"><h2 style="margin:0">涨跌根因溯源 · K线识庄 · 续航与止跌判定</h2>{phase_chip}</div>'
            f'<div class="grid-2">{"".join(md_cards)}</div>'
            f'</section>'
        )

    # Trade Plan
    tp = structured.get("trade_plan")
    if isinstance(tp, dict) and any(tp.get(k) for k in ("entry_zone", "stop_loss", "take_profit_1")):
        ruler = _render_price_ruler_html(tp, snapshot)
        tp_cells = []
        for k, lbl, cls in (
            ("entry_zone", "观察入场区", ""),
            ("stop_loss", "硬止损位", "text-bear"),
            ("take_profit_1", "目标位 1", "text-bull"),
            ("take_profit_2", "目标位 2", "text-accent"),
            ("risk_reward", "盈亏比", ""),
            ("position_pct", "建议仓位", ""),
        ):
            if tp.get(k):
                tp_cells.append(
                    f'<div class="subcard"><div class="kpi-label">{lbl}</div>'
                    f'<div class="mono {cls}" style="font-size:13px;font-weight:700;margin-top:4px">{_esc(tp[k])}</div></div>'
                )
        inv = (
            f'<p style="margin:12px 0 0;font-size:12.5px"><strong style="color:var(--text)">失效条件：</strong>'
            f'{_format_cited_html(str(tp["invalidation_rule"]))}</p>'
            if tp.get("invalidation_rule")
            else ""
        )
        bias_chip = f'<span class="chip chip-accent mono">{_esc(tp["bias"])}</span>' if tp.get("bias") else ""
        sections.append(
            f'<section class="card">'
            f'<div class="verdict-row"><h2 style="margin:0">可执行交易计划与价位标尺</h2>{bias_chip}</div>'
            f'{ruler}<div class="grid-4">{"".join(tp_cells)}</div>{inv}'
            f'</section>'
        )

    # Scenarios
    scenarios = structured.get("scenarios")
    if isinstance(scenarios, list) and scenarios:
        sc_cards = []
        for sc in scenarios[:4]:
            if not isinstance(sc, dict):
                continue
            sc_type = str(sc.get("type") or "").lower()
            cls = "text-bull" if "bull" in sc_type else "text-bear" if "bear" in sc_type else "text-accent"
            prob = f"{sc['probability_pct']}%" if sc.get("probability_pct") is not None else ""
            sc_cards.append(
                f'<div class="subcard">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">'
                f'<strong class="{cls}" style="font-size:13px">{_esc(sc.get("label") or sc.get("type") or "情景")}</strong>'
                f'<span class="mono" style="font-size:11.5px;color:var(--text-3)">{_esc(prob)}</span></div>'
                f'<p style="margin:0 0 4px;font-size:12.5px"><strong>触发：</strong>{_format_cited_html(str(sc.get("trigger") or ""))}</p>'
                f'<p style="margin:0;font-size:12.5px"><strong>目标：</strong>{_format_cited_html(str(sc.get("target_range") or ""))}</p>'
                f'</div>'
            )
        if sc_cards:
            sections.append(
                f'<section class="card"><h2>情景推演矩阵</h2><div class="grid-3">{"".join(sc_cards)}</div></section>'
            )

    # Discovered Picks
    if ctx["discovered_picks"]:
        pick_cards = []
        for p in ctx["discovered_picks"][:8]:
            if not isinstance(p, dict) or not p.get("symbol"):
                continue
            pick_cards.append(
                f'<div class="subcard">'
                f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:6px">'
                f'<span class="mono text-accent" style="font-weight:700">{_esc(p["symbol"])}</span>'
                f'<strong style="font-size:13px">{_esc(p.get("name") or "")}</strong>'
                f'<span class="chip" style="font-size:10.5px">{_esc(p.get("role_in_chain") or "")}</span>'
                f'</div>'
                f'<p style="margin:0 0 4px;font-size:12.5px;color:var(--text)">{_format_cited_html(str(p.get("thesis") or ""))}</p>'
                + (
                    f'<p style="margin:0;font-size:11.5px;color:var(--warn)">风险：{_esc(p["risk"])}</p>'
                    if p.get("risk")
                    else ""
                )
                + "</div>"
            )
        if pick_cards:
            sections.append(
                f'<section class="card"><h2>挖掘候选标的清单</h2><div class="grid-2">{"".join(pick_cards)}</div></section>'
            )

    # Key Facts
    if ctx["facts"]:
        items = "".join(f"<li>{_format_cited_html(str(f))}</li>" for f in ctx["facts"][:15])
        sections.append(f'<section class="card"><h2>关键事实锚点</h2><ul>{items}</ul></section>')

    # Multi-Agent Opinions
    if ctx["agent_opinions"]:
        op_cards = []
        for role, op in ctx["agent_opinions"].items():
            if not isinstance(op, dict):
                continue
            reasoning = str(op.get("reasoning") or "").strip()
            if not reasoning:
                continue
            stance = str(op.get("stance") or "neutral")
            st_cls = "text-bull" if "bull" in stance.lower() or "buy" in stance.lower() else "text-bear" if "bear" in stance.lower() or "sell" in stance.lower() else "text-warn"
            op_cards.append(
                f'<div class="subcard">'
                f'<div style="display:flex;justify-content:space-between;margin-bottom:6px">'
                f'<strong style="font-size:13px">{_esc(role)}</strong>'
                f'<span class="mono {st_cls}" style="font-size:11.5px;font-weight:700">{_esc(stance)}</span></div>'
                f'<p style="margin:0;font-size:12.5px">{_format_cited_html(reasoning)}</p>'
                f'</div>'
            )
        if op_cards:
            sections.append(
                f'<section class="card"><h2>多智体分席观点</h2><div class="grid-2">{"".join(op_cards)}</div></section>'
            )

    # Trading Implication & Risk Warning
    if ctx["trading_implication"] or ctx["risk_warning"]:
        blocks = []
        if ctx["trading_implication"]:
            blocks.append(
                f'<div class="card"><h2>交易与操作含义</h2>'
                f'<p style="margin:0">{_format_cited_html(ctx["trading_implication"])}</p></div>'
            )
        if ctx["risk_warning"]:
            blocks.append(
                f'<div class="card card-bear"><h2 class="text-bear">风控警示</h2>'
                f'<p style="margin:0;color:var(--text)">{_format_cited_html(ctx["risk_warning"])}</p></div>'
            )
        sections.extend(blocks)

    # Debate Transcript
    if ctx["debate_transcript"]:
        turns_html = []
        for turn in ctx["debate_transcript"][:8]:
            if not isinstance(turn, dict) or not turn.get("content"):
                continue
            is_bull = str(turn.get("speaker") or "").lower() == "bull"
            cls = "text-bull" if is_bull else "text-bear"
            turns_html.append(
                f'<div class="subcard">'
                f'<div class="subcard-title {cls}">第 {_esc(turn.get("round", 1))} 轮 · {_esc(turn.get("label") or turn.get("speaker"))}</div>'
                f'<p style="margin:0;font-size:12.5px">{_format_cited_html(str(turn["content"]))}</p>'
                f'</div>'
            )
        if turns_html:
            sections.append(
                f'<section class="card"><h2>多空对抗实录</h2><div class="grid-2">{"".join(turns_html)}</div></section>'
            )

    # Evidence Ledger
    if ctx["evidence"]:
        ev_items = "".join(f"<li>{_format_cited_html(str(ev))}</li>" for ev in ctx["evidence"][:16])
        sections.append(f'<section class="card"><h2>证据溯源</h2><ul>{ev_items}</ul></section>')

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(title)} — AlphaLoop 深度投研报告</title>
  <style>{_theme_css(theme)}</style>
</head>
<body>
  <article class="report-shell">
    <header class="topbar">
      <div class="topbar-left">
        <span class="mono" style="font-size:14px;font-weight:800">{_esc(run.symbol)}</span>
        <span class="chip mono">{_esc(ctx["market_label"])}</span>
        <span class="chip chip-accent mono">{_esc(ctx["timeframe"])}</span>
        <span class="mono" style="font-size:11.5px;color:var(--text-3)">#{run.id} · {_esc(ctx["model"])}</span>
      </div>
      <div class="mono" style="font-size:11.5px;color:var(--text-3)">{_esc(ctx["date_str"])}</div>
    </header>
    <h1>{_esc(title)}</h1>
    {"".join(sections)}
    <footer class="footer mono">
      <span>AlphaLoop · Multi-Agent Institutional Research Desk</span>
      <span>Run #{run.id} · {_esc(run.symbol)}</span>
    </footer>
  </article>
</body>
</html>"""


def _inline_md_to_html(line: str) -> str:
    """Convert inline Markdown syntax safely (XSS-escaped first)."""
    s = _esc(line)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
    s = re.sub(r"\[(E\d+)\]", r'<span class="cite-pill">\1</span>', s)
    return s


def render_markdown_to_styled_html(
    title: str,
    markdown_text: str,
    *,
    theme: str = "dark",
) -> str:
    """Render arbitrary Markdown into AlphaLoop's VOLT styled HTML report shell."""
    lines = (markdown_text or "").splitlines()
    out: list[str] = []
    in_ul = False
    in_code = False
    in_table = False
    code_buf: list[str] = []
    table_rows: list[list[str]] = []

    def close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    def flush_table() -> None:
        nonlocal in_table, table_rows
        if not in_table or not table_rows:
            in_table = False
            table_rows = []
            return
        head = table_rows[0]
        body = table_rows[1:]
        th = "".join(f"<th>{_inline_md_to_html(c)}</th>" for c in head)
        trs = "".join(
            "<tr>" + "".join(f"<td>{_inline_md_to_html(c)}</td>" for c in row) + "</tr>"
            for row in body
        )
        out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
        in_table = False
        table_rows = []

    for raw_line in lines:
        line = raw_line.rstrip()
        if line.startswith("```"):
            close_ul()
            flush_table()
            if in_code:
                out.append(f"<pre><code>{_esc(chr(10).join(code_buf))}</code></pre>")
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw_line)
            continue

        stripped = line.strip()
        if not stripped:
            close_ul()
            flush_table()
            continue

        # Markdown table
        if stripped.startswith("|") and stripped.endswith("|"):
            close_ul()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells):
                in_table = True
                continue
            in_table = True
            table_rows.append(cells)
            continue
        flush_table()

        m_head = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_head:
            close_ul()
            lvl = len(m_head.group(1))
            tag = f"h{min(lvl, 3)}"
            out.append(f"<{tag}>{_inline_md_to_html(m_head.group(2))}</{tag}>")
            continue

        if stripped.startswith("> "):
            close_ul()
            out.append(f"<blockquote>{_inline_md_to_html(stripped[2:])}</blockquote>")
            continue

        m_li = re.match(r"^[-*•]\s+(.+)$", stripped)
        if m_li:
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline_md_to_html(m_li.group(1))}</li>")
            continue

        close_ul()
        out.append(f"<p>{_inline_md_to_html(stripped)}</p>")

    close_ul()
    flush_table()
    if in_code and code_buf:
        out.append(f"<pre><code>{_esc(chr(10).join(code_buf))}</code></pre>")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(title)} — AlphaLoop 知识库研报</title>
  <style>{_theme_css(theme)}</style>
</head>
<body>
  <article class="report-shell">
    <div class="card">
      {"".join(out) or "<p>（文档内容为空）</p>"}
    </div>
    <footer class="footer mono">
      <span>AlphaLoop · Knowledge Base Archive</span>
      <span>{_esc(title)}</span>
    </footer>
  </article>
</body>
</html>"""

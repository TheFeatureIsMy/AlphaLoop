"""Daily Decision Card Service (P1 #5 — high-signal cross-market daily briefing).

Inspired by ``daily_stock_analysis``'s zero-friction daily decision card, tailored for
personal cross-market quant (Crypto + US Equities + FX + Polymarket):
  1. Risk & Overfitting Gate Pulse (firewall locks, active deployments, gate pass/block counts)
  2. Watchlist Market Pulse (real quotes via market_data_bus; unavailable -> available=False, never 0)
  3. Polymarket Mispricing Radar (top actionable event-probability edges)
  4. Portfolio & 24h Order Digest (open deployments + recent journal PnL/orders)
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.domain.strategy import OverfittingGateEvaluation
from app.models.v3_execution import StrategyDeployment, TradeJournalEntry
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.market_data_bus import market_data_bus
from app.services.notification_dispatcher import build_app_url, dispatch_notification
from app.services.order_ticket_notifier import SHANGHAI_TZ
from app.services.polymarket_edge_service import scan_polymarket_edges
from app.services.system_settings import SystemSettingsService

logger = logging.getLogger(__name__)

DAILY_CARD_SETTING_CATEGORY = "daily_card"
DEFAULT_WATCHLIST_SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "SPY"]


def _setting_key(tenant_id: int | None) -> str:
    return "daily_card.config" if tenant_id is None else f"daily_card.config.tenant.{tenant_id}"


def get_daily_card_config(db: Session, tenant_id: int | None = None) -> dict[str, Any]:
    """Read personal Daily Decision Card config (watchlist, push channel, schedule)."""
    svc = SystemSettingsService()
    row = svc.get(db, _setting_key(tenant_id))
    raw = dict(row.value) if row is not None and isinstance(row.value, dict) else {}

    symbols = raw.get("symbols")
    if not isinstance(symbols, list) or not symbols:
        symbols = list(DEFAULT_WATCHLIST_SYMBOLS)
    else:
        symbols = [str(s).strip().upper() for s in symbols if str(s).strip()][:20]

    return {
        "enabled": bool(raw.get("enabled", False)),
        "symbols": symbols,
        "daily_time_utc8": str(raw.get("daily_time_utc8") or "08:30"),
        "push_channel": str(raw.get("push_channel") or "").strip().lower(),
        "account_equity": float(raw.get("account_equity") or 10_000.0),
        "polymarket_candidates": list(raw.get("polymarket_candidates") or [])[:15],
        "last_sent_date": raw.get("last_sent_date"),
    }


def save_daily_card_config(
    db: Session,
    tenant_id: int | None,
    patch: dict[str, Any],
    *,
    updated_by: str = "api",
) -> dict[str, Any]:
    """Merge and persist Daily Decision Card config into ``system_settings``."""
    cur = get_daily_card_config(db, tenant_id=tenant_id)
    if "enabled" in patch and patch["enabled"] is not None:
        cur["enabled"] = bool(patch["enabled"])
    if "symbols" in patch and isinstance(patch["symbols"], list):
        cleaned = [str(s).strip().upper() for s in patch["symbols"] if str(s).strip()][:20]
        if cleaned:
            cur["symbols"] = cleaned
    if "daily_time_utc8" in patch and patch["daily_time_utc8"]:
        cur["daily_time_utc8"] = str(patch["daily_time_utc8"]).strip()[:5]
    if "push_channel" in patch and patch["push_channel"] is not None:
        cur["push_channel"] = str(patch["push_channel"]).strip().lower()
    if "account_equity" in patch and patch["account_equity"] is not None:
        eq = float(patch["account_equity"])
        if math.isfinite(eq) and eq > 0:
            cur["account_equity"] = eq
    if "polymarket_candidates" in patch and isinstance(patch["polymarket_candidates"], list):
        cur["polymarket_candidates"] = list(patch["polymarket_candidates"])[:15]
    if "last_sent_date" in patch:
        cur["last_sent_date"] = patch["last_sent_date"]

    SystemSettingsService().upsert(
        db,
        key=_setting_key(tenant_id),
        value=cur,
        category=DAILY_CARD_SETTING_CATEGORY,
        updated_by=updated_by,
    )
    return cur


def _classify_watchlist_signal(change_pct_24h: float | None, rsi_14: float | None) -> tuple[str, str]:
    if change_pct_24h is None and rsi_14 is None:
        return "DATA_UNAVAILABLE", "实时行情暂不可用，不输出猜测方向"
    if rsi_14 is not None and rsi_14 <= 30.0:
        return "OVERSOLD_WATCH", f"RSI={rsi_14:.1f} 进入超卖区，关注左侧反转或低吸信号"
    if rsi_14 is not None and rsi_14 >= 72.0:
        return "OVERBOUGHT_WATCH", f"RSI={rsi_14:.1f} 偏热，严控追高并关注移动止盈"
    if change_pct_24h is not None and change_pct_24h >= 4.0:
        return "BULL_MOMENTUM", f"24h 强势 +{change_pct_24h:.2f}%，顺势跟踪回踩入场机会"
    if change_pct_24h is not None and change_pct_24h <= -4.0:
        return "BEAR_PRESSURE", f"24h 下挫 {change_pct_24h:.2f}%，防范波动率放大与止损风险"
    return "NEUTRAL", "区间震荡，等待高信噪比突破或事件催化剂"


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


async def build_daily_decision_card(
    db: Session,
    *,
    tenant_id: int | None = None,
    symbols_override: list[str] | None = None,
    polymarket_candidates_override: list[dict[str, Any]] | None = None,
    now_utc8: datetime | None = None,
) -> dict[str, Any]:
    """Build today's structured Daily Decision Card across Risk, Watchlist, Polymarket & Portfolio."""
    cfg = get_daily_card_config(db, tenant_id=tenant_id)
    now_cn = now_utc8 or datetime.now(SHANGHAI_TZ)
    today_str = now_cn.strftime("%Y-%m-%d")
    symbols = [s.strip().upper() for s in (symbols_override or cfg["symbols"]) if str(s).strip()][:20]

    # 1. Risk & Overfitting Gate Pulse
    locks = AccountRiskFirewall.current_locks(tenant_id=tenant_id)
    dep_q = db.query(StrategyDeployment)
    dep_q = dep_q.filter(StrategyDeployment.tenant_id == tenant_id) if tenant_id is not None else dep_q.filter(StrategyDeployment.tenant_id.is_(None))
    deployments = dep_q.all()
    active_deps = [d for d in deployments if d.status == "active"]
    nautilus_active = [d for d in active_deps if (d.engine_driver or "") == "nautilus_sidecar"]

    gate_stmt = select(OverfittingGateEvaluation).order_by(desc(OverfittingGateEvaluation.evaluated_at)).limit(50)
    if tenant_id is not None:
        gate_stmt = gate_stmt.where(OverfittingGateEvaluation.tenant_id == tenant_id)
    recent_gates = list(db.scalars(gate_stmt).all())
    # Deduplicate by dsl_hash (latest evaluation per strategy artifact)
    latest_by_hash: dict[str, OverfittingGateEvaluation] = {}
    for ev in recent_gates:
        if ev.dsl_hash not in latest_by_hash:
            latest_by_hash[ev.dsl_hash] = ev
    gates_passed = sum(1 for ev in latest_by_hash.values() if ev.passed and ev.status == "PASSED")
    gates_blocked = len(latest_by_hash) - gates_passed

    risk_pulse = {
        "firewall_blocked": bool(locks),
        "active_locks": locks,
        "active_deployments": len(active_deps),
        "nautilus_active_deployments": len(nautilus_active),
        "total_deployments": len(deployments),
        "overfitting_gates_passed": gates_passed,
        "overfitting_gates_blocked": gates_blocked,
    }

    # 2. Watchlist Market Pulse (strict zero-honesty: missing quotes stay available=False, price=None)
    watchlist_items: list[dict[str, Any]] = []
    for sym in symbols:
        quote: dict[str, Any] | None = None
        try:
            q = await market_data_bus.get_quote(sym)
            if isinstance(q, dict) and _finite(q.get("price")) is not None and float(q["price"]) > 0:
                quote = q
        except Exception as exc:
            logger.debug("Daily card quote lookup failed for %s: %s", sym, exc)

        if quote is None:
            watchlist_items.append({
                "symbol": sym,
                "available": False,
                "price": None,
                "change_pct_24h": None,
                "rsi_14": None,
                "action_tag": "DATA_UNAVAILABLE",
                "summary": "实时行情暂不可用，不以 0 替代",
            })
            continue

        px = round(float(quote["price"]), 6)
        chg = _finite(quote.get("change_pct_24h"))
        rsi = _finite(quote.get("rsi_14"))
        tag, summary = _classify_watchlist_signal(chg, rsi)
        watchlist_items.append({
            "symbol": sym,
            "available": True,
            "price": px,
            "change_pct_24h": round(chg, 2) if chg is not None else None,
            "rsi_14": round(rsi, 1) if rsi is not None else None,
            "action_tag": tag,
            "summary": summary,
        })

    # 3. Polymarket Mispricing Radar
    pm_candidates = (
        polymarket_candidates_override
        if polymarket_candidates_override is not None
        else cfg.get("polymarket_candidates") or []
    )
    polymarket_radar = scan_polymarket_edges(
        pm_candidates,
        account_equity=float(cfg["account_equity"]),
        tenant_id=tenant_id,
    ) if pm_candidates else {
        "actionable_count": 0,
        "rejected_count": 0,
        "total_proposed_notional_usd": 0.0,
        "actionable": [],
        "rejected": [],
    }

    # 4. Portfolio & 24h Order Digest
    since_24h = datetime.now(timezone.utc) - timedelta(hours=24)
    j_q = db.query(TradeJournalEntry).filter(TradeJournalEntry.closed_at >= since_24h)
    j_q = j_q.filter(TradeJournalEntry.tenant_id == tenant_id) if tenant_id is not None else j_q.filter(TradeJournalEntry.tenant_id.is_(None))
    recent_trades = j_q.order_by(TradeJournalEntry.closed_at.desc()).limit(50).all()
    pnl_24h = round(sum(float(t.pnl_usd or 0.0) for t in recent_trades), 2)
    portfolio_digest = {
        "trades_24h": len(recent_trades),
        "realized_pnl_24h_usd": pnl_24h,
        "active_deployment_names": [d.name for d in active_deps[:6]],
    }

    card = {
        "date_utc8": today_str,
        "generated_at": now_cn.isoformat(),
        "headline": _build_headline(risk_pulse, watchlist_items, polymarket_radar),
        "risk_pulse": risk_pulse,
        "watchlist": watchlist_items,
        "polymarket_radar": {
            "actionable_count": polymarket_radar["actionable_count"],
            "total_proposed_notional_usd": polymarket_radar["total_proposed_notional_usd"],
            "top_opportunities": polymarket_radar["actionable"][:5],
        },
        "portfolio_digest": portfolio_digest,
    }
    card["markdown"] = render_daily_card_markdown(card)
    return card


def _build_headline(
    risk_pulse: dict[str, Any],
    watchlist: list[dict[str, Any]],
    pm: dict[str, Any],
) -> str:
    if risk_pulse["firewall_blocked"]:
        return "⚠️ 全局风控熔断已激活：禁止新开仓，仅允许减仓平仓"
    pm_cnt = int(pm.get("actionable_count") or 0)
    hot = [w["symbol"] for w in watchlist if w["action_tag"] in ("BULL_MOMENTUM", "OVERSOLD_WATCH", "BEAR_PRESSURE")]
    parts: list[str] = []
    if pm_cnt > 0:
        parts.append(f"Polymarket 发现 {pm_cnt} 个正向偏差机会")
    if hot:
        parts.append(f"自选异动：{'、'.join(hot[:3])}")
    if not parts:
        parts.append("市场平稳，无紧急异动信号")
    return " · ".join(parts)


def render_daily_card_markdown(card: dict[str, Any]) -> str:
    """Render concise high-SNR Markdown suitable for Telegram / Bark / DingTalk / iOS."""
    rp = card["risk_pulse"]
    pd_blk = card["portfolio_digest"]
    lines = [
        f"### AlphaLoop 每日决策看板 ({card['date_utc8']})",
        f"**摘要**：{card['headline']}",
        "",
        f"**风控与门禁**：防火墙 `{'已熔断' if rp['firewall_blocked'] else '正常'}` · 活跃托管 `{rp['active_deployments']}`（Nautilus `{rp['nautilus_active_deployments']}`）· 过拟合门禁通过 `{rp['overfitting_gates_passed']}` / 阻断 `{rp['overfitting_gates_blocked']}`",
        "",
        "**自选标的脉冲**：",
    ]
    for w in card["watchlist"]:
        if not w["available"]:
            lines.append(f"- `{w['symbol']}`：行情暂不可用")
        else:
            chg_s = f"{w['change_pct_24h']:+.2f}%" if w["change_pct_24h"] is not None else "—"
            rsi_s = f"RSI {w['rsi_14']:.1f}" if w["rsi_14"] is not None else "RSI —"
            lines.append(f"- `{w['symbol']}` `${w['price']}` ({chg_s} | {rsi_s}) → **{w['action_tag']}**：{w['summary']}")

    top_pm = card["polymarket_radar"]["top_opportunities"]
    if top_pm:
        lines.append("")
        lines.append("**Polymarket 概率偏差机会**：")
        for opp in top_pm:
            lines.append(
                f"- `{opp['chosen_outcome']}` {opp.get('question') or opp['market_id']} | "
                f"估计 `{opp['side_prob']:.0%}` vs 盘口 `{opp['market_ask']:.0%}` "
                f"(+{opp['net_edge_bps']:.0f}bps) → 建议 `${opp['recommended_notional_usd']:.2f}`"
            )

    lines.extend([
        "",
        f"**24h 账本摘要**：成交 `{pd_blk['trades_24h']}` 笔 · 已实现 PnL `${pd_blk['realized_pnl_24h_usd']:+.2f}`",
    ])
    return "\n".join(lines)


async def push_daily_decision_card(
    db: Session,
    *,
    tenant_id: int | None = None,
    channel_override: str | None = None,
    mark_sent_date: str | None = None,
    now_utc8: datetime | None = None,
) -> dict[str, Any]:
    """Build today's Daily Decision Card and dispatch it to the configured primary push channel."""
    cfg = get_daily_card_config(db, tenant_id=tenant_id)
    card = await build_daily_decision_card(db, tenant_id=tenant_id, now_utc8=now_utc8)
    channel = (channel_override if channel_override is not None else cfg.get("push_channel") or "").strip().lower()
    channels = [channel] if channel else None

    deliveries = await dispatch_notification(
        db,
        tenant_id,
        title=f"AlphaLoop 每日决策看板 · {card['date_utc8']}",
        message=card["markdown"],
        level="critical" if card["risk_pulse"]["firewall_blocked"] else "info",
        channels=channels,
        action_url=build_app_url("/"),
        action_title="打开 AlphaLoop 驾驶舱",
    )
    if mark_sent_date:
        save_daily_card_config(
            db,
            tenant_id,
            {"last_sent_date": mark_sent_date},
            updated_by="daily_card_scheduler",
        )
    return {
        "dispatched": True,
        "date_utc8": card["date_utc8"],
        "channels_requested": channels or ["all_enabled"],
        "deliveries": deliveries,
        "card": card,
    }


def list_enabled_daily_card_tenant_scopes(db: Session) -> list[int | None]:
    """List tenant scopes (None = personal/default) that have ``daily_card.config`` enabled."""
    from app.models.system_settings import SystemSetting

    rows = (
        db.query(SystemSetting)
        .filter(SystemSetting.category == DAILY_CARD_SETTING_CATEGORY)
        .all()
    )
    scopes: list[int | None] = []
    for r in rows:
        if not isinstance(r.value, dict) or not r.value.get("enabled"):
            continue
        if r.key == "daily_card.config":
            scopes.append(None)
        elif r.key.startswith("daily_card.config.tenant."):
            try:
                scopes.append(int(r.key.rsplit(".", 1)[-1]))
            except ValueError:
                continue
    return scopes

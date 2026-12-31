"""Custom Price, Technical Indicator, and Drawdown Real-Time Alert Engine."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.database import WorkerSessionLocal
from app.models.v3_execution import PortfolioEquitySnapshot, PriceAlertRule
from app.services.market_data_bus import market_data_bus
from app.services.providers.base import ProviderCategory
from app.services.providers.config_service import ProviderConfigService
from app.services.providers.registry import registry

logger = logging.getLogger(__name__)

CONDITION_LABELS: dict[str, str] = {
    "price_above": "价格突破上限",
    "price_below": "价格跌破下限",
    "change_pct_above": "涨幅超过阈值",
    "change_pct_below": "跌幅超过阈值",
    "rsi_below": "RSI(14) 超卖低于",
    "rsi_above": "RSI(14) 超买高于",
    "drawdown_above": "组合回撤超过",
}


class AlertEngineService:
    """Evaluates active PriceAlertRule rows and dispatches multi-channel notifications."""

    async def evaluate_rule(self, db: Session, rule: PriceAlertRule) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        # Respect cooldown window
        if rule.last_triggered_at is not None:
            last = rule.last_triggered_at
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if now - last < timedelta(minutes=max(1, int(rule.cooldown_minutes or 30))):
                return {"rule_id": rule.id, "triggered": False, "reason": "cooldown"}

        observed: float | None = None
        triggered = False
        ctype = rule.condition_type

        if ctype == "drawdown_above":
            q = db.query(PortfolioEquitySnapshot)
            q = q.filter(PortfolioEquitySnapshot.tenant_id.is_(None)) if rule.tenant_id is None else q.filter(PortfolioEquitySnapshot.tenant_id == rule.tenant_id)
            snap = q.order_by(PortfolioEquitySnapshot.snapshot_date.desc()).first()
            if snap is not None:
                observed = abs(float(snap.drawdown_pct or 0.0))
                triggered = observed >= abs(float(rule.threshold))
        else:
            quote = await market_data_bus.get_quote(rule.symbol)
            if quote is None:
                return {"rule_id": rule.id, "triggered": False, "reason": "quote_unavailable"}
            if ctype in ("price_above", "price_below"):
                observed = float(quote["price"])
                triggered = observed >= rule.threshold if ctype == "price_above" else observed <= rule.threshold
            elif ctype in ("change_pct_above", "change_pct_below"):
                observed = float(quote.get("change_pct_24h") or 0.0)
                triggered = observed >= rule.threshold if ctype == "change_pct_above" else observed <= rule.threshold
            elif ctype in ("rsi_below", "rsi_above"):
                rsi = quote.get("rsi_14")
                if rsi is None:
                    candles = await market_data_bus.get_candles(rule.symbol, "1d", limit=30)
                    from app.services.market_data_bus import _quick_rsi_14

                    closes = [float(c["close"]) for c in candles if float(c.get("close", 0)) > 0]
                    rsi = _quick_rsi_14(closes)
                if rsi is not None:
                    observed = float(rsi)
                    triggered = observed <= rule.threshold if ctype == "rsi_below" else observed >= rule.threshold

        rule.last_observed_value = round(observed, 4) if observed is not None else None
        if not triggered:
            db.flush()
            return {"rule_id": rule.id, "triggered": False, "observed": rule.last_observed_value}

        # Triggered — update record & dispatch to configured channels
        rule.last_triggered_at = now
        rule.trigger_count = int(rule.trigger_count or 0) + 1
        db.flush()

        title = f"[AlphaLoop 告警] {rule.symbol} {CONDITION_LABELS.get(ctype, ctype)} {rule.threshold}"
        body = (
            f"标的：{rule.symbol}\n"
            f"条件：{CONDITION_LABELS.get(ctype, ctype)} {rule.threshold}\n"
            f"当前观测值：{rule.last_observed_value}\n"
            f"备注：{rule.note or '无'}"
        )
        deliveries = await self._dispatch(
            db,
            tenant_id=rule.tenant_id,
            channels=list(rule.channels or ["inbox"]),
            title=title,
            body=body,
            symbol=rule.symbol,
        )
        return {
            "rule_id": rule.id,
            "triggered": True,
            "observed": rule.last_observed_value,
            "deliveries": deliveries,
        }

    async def _dispatch(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        channels: list[str],
        title: str,
        body: str,
        symbol: str | None = None,
    ) -> list[dict[str, Any]]:
        import urllib.parse

        from app.services.notification_dispatcher import build_app_url, resolve_bark_url_for_tenant

        # Broadcast live price_alert over WebSocket for foreground iOS/Web clients
        try:
            from app.routers.websocket import manager as ws_manager

            await ws_manager.broadcast(
                "price_alert",
                {"title": title, "message": body, "symbol": symbol or ""},
                tenant_id=tenant_id,
            )
        except Exception:
            pass

        results: list[dict[str, Any]] = []
        cfg_svc = ProviderConfigService()
        rows = cfg_svc.list(db, category="notification", enabled_only=True, tenant_id=tenant_id)
        by_name = {r.provider_name: r for r in rows}

        buttons: list[dict[str, str]] = []
        if symbol:
            encoded = urllib.parse.quote(symbol, safe="")
            trade_url = build_app_url(f"/trade?symbol={encoded}")
            research_url = build_app_url(f"/research?tab=ai&symbol={encoded}")
            if trade_url:
                buttons.append({"title": "打开实战终端", "actionURL": trade_url})
            if research_url:
                buttons.append({"title": "看 AI 研报", "actionURL": research_url})
        else:
            alerts_url = build_app_url("/journal?tab=alerts")
            if alerts_url:
                buttons.append({"title": "查看告警中心", "actionURL": alerts_url})

        bark_dispatched = False
        for ch in channels:
            ch_low = str(ch).strip().lower()
            if ch_low == "inbox":
                results.append({"channel": "inbox", "ok": True})
                continue
            if ch_low == "bark":
                bark_url, bark_cfg = resolve_bark_url_for_tenant(db, tenant_id)
                adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
                if not bark_url or adapter is None:
                    results.append({"channel": "bark", "ok": False, "error": "provider_not_configured"})
                    continue
                ok, _, err = await adapter.send_message(
                    {"bark_url": bark_url},
                    bark_cfg,
                    title=title,
                    markdown_text=body,
                    url="alphaloop://opportunities",
                    group="AlphaLoop-Alert",
                    level="timeSensitive",
                )
                bark_dispatched = True
                results.append({"channel": "bark", "ok": bool(ok), **({"error": err} if err else {})})
                continue
            row = by_name.get(ch_low)
            if row is None:
                results.append({"channel": ch_low, "ok": False, "error": "provider_not_configured"})
                continue
            adapter = registry.get(ProviderCategory.NOTIFICATION, ch_low)
            if adapter is None or not hasattr(adapter, "send_message"):
                results.append({"channel": ch_low, "ok": False, "error": "adapter_missing"})
                continue
            try:
                creds = cfg_svc.decrypt_credentials(row) or {}
                if ch_low == "dingtalk":
                    ok, _, err = await adapter.send_message(
                        creds,
                        row.config or {},
                        title=title,
                        markdown_text=body,
                        buttons=buttons or None,
                    )
                elif ch_low == "wxpusher":
                    ok, _, err = await adapter.send_message(
                        creds,
                        row.config or {},
                        title=title,
                        markdown_text=body,
                        url=buttons[0]["actionURL"] if buttons else None,
                    )
                else:
                    ok, _, err = await adapter.send_message(
                        creds,
                        row.config or {},
                        title=title,
                        markdown_text=body,
                    )
                results.append({"channel": ch_low, "ok": bool(ok), **({"error": err} if err else {})})
            except Exception as exc:
                results.append({"channel": ch_low, "ok": False, "error": str(exc)[:160]})

        # Auto-mirror triggered alerts to iPhone via Bark whenever Bark is configured (and not already sent)
        import os

        if not bark_dispatched and not os.environ.get("PYTEST_CURRENT_TEST"):
            bark_url, bark_cfg = resolve_bark_url_for_tenant(db, tenant_id)
            adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
            if bark_url and adapter is not None:
                try:
                    ok, _, err = await adapter.send_message(
                        {"bark_url": bark_url},
                        bark_cfg,
                        title=title,
                        markdown_text=body,
                        url="alphaloop://opportunities",
                        group="AlphaLoop-Alert",
                        level="timeSensitive",
                    )
                    results.append({"channel": "bark", "ok": bool(ok), **({"error": err} if err else {})})
                except Exception as exc:
                    results.append({"channel": "bark", "ok": False, "error": str(exc)[:160]})
        return results

    async def run_cycle(self) -> dict[str, int]:
        db = WorkerSessionLocal()
        try:
            rules = (
                db.query(PriceAlertRule)
                .filter(PriceAlertRule.enabled.is_(True))
                .order_by(PriceAlertRule.id.asc())
                .limit(200)
                .all()
            )
            checked = 0
            triggered = 0
            for rule in rules:
                try:
                    res = await self.evaluate_rule(db, rule)
                    checked += 1
                    if res.get("triggered"):
                        triggered += 1
                except Exception as exc:
                    logger.warning("Alert rule %s evaluation failed: %s", rule.id, exc)
            db.commit()
            return {"checked": checked, "triggered": triggered}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


class PriceAlertEvaluatorScheduler:
    """Periodic background evaluator for custom user price/indicator/drawdown alerts."""

    def __init__(self, interval_s: float = 30.0) -> None:
        self._interval_s = max(10.0, float(interval_s))
        self._engine = AlertEngineService()
        self._task: asyncio.Task | None = None

    async def _loop(self) -> None:
        while True:
            try:
                await self._engine.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("PriceAlertEvaluatorScheduler error: %s", exc)
            await asyncio.sleep(self._interval_s)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

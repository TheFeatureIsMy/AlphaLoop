#!/usr/bin/env python3
"""Zero-dependency stateful mock server for iOS Simulator previews and manual UI testing.

Usage: python3 scripts/ios_preview_mock_server.py [port]
Binds 127.0.0.1 and serves stateful in-memory fixtures mirroring real FastAPI shapes.
"""
from __future__ import annotations

import json
import math
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SEED_SIGNAL_ID = "8d9b6c3a-1234-4abc-8def-0123456789ab"
ETH_SIGNAL_ID = "b7c1e2f0-2222-4abc-8def-0123456789ab"
SOL_SIGNAL_ID = "c8d2f3a1-3333-4abc-8def-0123456789ab"
NVDA_SIGNAL_ID = "d9e3a4b2-4444-4abc-8def-0123456789ab"
ALLOWED_DEPLOYMENT_ACTIONS = {"pause", "resume", "stop", "run-now"}


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date_str(days_offset: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days_offset)).strftime("%Y-%m-%d")


def _num(value, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default: int = 0) -> int:
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _make_signal(
    signal_id: str,
    symbol: str,
    direction: str,
    confidence: float,
    entry: float,
    sl: float,
    tp: float,
    thesis: str,
    reasoning: str,
    risk: str,
    timeframe: str = "4h",
) -> dict:
    return {
        "id": signal_id,
        "symbol": symbol,
        "direction": direction,
        "status": "active",
        "score": round(confidence * 100, 1),
        "confidence": confidence,
        "source_type": "ai_research",
        "timeframe": timeframe,
        "thesis": thesis,
        "reasoning": reasoning,
        "risk_level": risk,
        "created_at": _iso_now(),
        "can_live_trade": True,
        "entry_price": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "trigger_condition": {"type": "price_break", "level": round(entry * 1.01, 6), "confirm_bars": 2},
        "current_state": {"last_price": round(entry * 1.006, 6), "rsi_14": 58.4, "funding_rate_pct": 0.01},
        "evidence": [
            {
                "id": f"{signal_id}-ev1",
                "evidence_type": "technical_structure",
                "evidence_ref": timeframe,
                "evidence_payload": {"summary": "4h 突破下降趋势线并放量站稳均线簇"},
                "quality_score": 0.88,
            },
            {
                "id": f"{signal_id}-ev2",
                "evidence_type": "onchain_flow",
                "evidence_ref": "spot_netflow",
                "evidence_payload": {"summary": "过去 24h 交易所净流出显著，现货买盘承接强"},
                "quality_score": 0.82,
            },
            {
                "id": f"{signal_id}-ev3",
                "evidence_type": "sentiment",
                "evidence_ref": "social_heat",
                "summary": "社交平台讨论热度上升但未达极端贪婪区间",
                "quality_score": 0.71,
            },
        ],
        "lifecycle_events": [
            {"id": f"{signal_id}-lc1", "event_type": "created", "to_status": "active", "reason": "AI 多因子融合评分触发", "created_at": _iso_now()},
        ],
    }


def _make_journal_trade(ref: str, mode: str, symbol: str, side: str, entry: float, exit_price: float, pnl: float, pct: float, setup: str, mistakes: list[str], notes: str) -> dict:
    return {
        "trade_ref": ref,
        "account_mode": mode,
        "symbol": symbol,
        "side": side,
        "entry_price": entry,
        "exit_price": exit_price,
        "pnl_usd": pnl,
        "pnl_pct": pct,
        "r_multiple": round(pct / 2.0, 2),
        "setup_tag": setup,
        "mistake_tags": mistakes,
        "notes": notes,
        "closed_at": _iso_now(),
    }


def _base_price(symbol: str) -> float:
    s = symbol.upper()
    if "BTC" in s:
        return 96480.0
    if "ETH" in s:
        return 3380.0
    if "SOL" in s:
        return 211.2
    if "NVDA" in s:
        return 141.2
    if "DOGE" in s:
        return 0.42
    return 100.0


def _candles(symbol: str, timeframe: str) -> list[dict]:
    tf_seconds = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "12h": 43200, "1d": 86400}.get(timeframe, 900)
    end_price = _base_price(symbol)
    step = end_price * 0.0025
    now_bucket = int(time.time()) // tf_seconds * tf_seconds
    bars = []
    close = end_price * 0.94
    for i in range(120):
        t = now_bucket - (119 - i) * tf_seconds
        wave = math.sin(i * 0.35) * step * 1.8 + math.cos(i * 0.13) * step
        open_p = close
        close = min(end_price * 1.05, max(end_price * 0.9, open_p + wave * 0.45 + step * 0.22))
        high = max(open_p, close) + step * (0.4 + abs(math.sin(i)) * 0.8)
        low = min(open_p, close) - step * (0.4 + abs(math.cos(i)) * 0.8)
        final_close = end_price if i == 119 else close
        final_open = open_p
        final_high = max(high, final_open, final_close)
        final_low = min(low, final_open, final_close)
        bars.append({
            "time": t,
            "open": round(final_open, 8),
            "high": round(final_high, 8),
            "low": round(final_low, 8),
            "close": round(final_close, 8),
            "volume": 1200 + (i % 17) * 85,
        })
    return bars


class MockState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.language = "zh-CN"
        self.theme = "dark"
        self.manual_blocked = False
        self.manual_reason = "ios_shield_manual"
        self.emergency_locked = False
        self.next_alert_id = 103
        self.next_order_seq = 1
        self.next_research_id = 905

        self.signals = [
            _make_signal(SEED_SIGNAL_ID, "BTC/USDT", "long", 0.87, 95800, 93100, 104500,
                         "日线突破收敛三角后放量回踩确认，现货 ETF 连续三日净流入，资金费率维持中性偏低。",
                         "4h 结构高低点同步抬升，订单簿买盘深度占优；若站稳 96,800 则打开通往 104,500 的流动性真空区。", "medium"),
            _make_signal(ETH_SIGNAL_ID, "ETH/USDT", "long", 0.79, 3380, 3245, 3780,
                         "ETH/BTC 汇率见底回升，质押流入增加，L2 手续费收入回暖。",
                         "1h 级别 RSI 背离后收复均线簇，交易所净流出放大。", "medium"),
            _make_signal(SOL_SIGNAL_ID, "SOL/USDT", "short", 0.72, 212.5, 221.8, 192.0,
                         "Meme 板块热度退潮，链上活跃地址回落，前高假突破后放量回落。",
                         "资金费率极端正向后多头拥挤，跌破 210 将触发连环止盈。", "high"),
            _make_signal(NVDA_SIGNAL_ID, "NVDA", "long", 0.76, 141.2, 136.5, 152.0,
                         "新一代数据中心 GPU 排产超预期，云厂商资本开支指引上调。",
                         "财报后跳空缺口未回补，机构大宗买入占比提升。", "low", timeframe="1d"),
        ]

        self.paper_positions = [
            {
                "id": "paper-pos-btc-001", "signal_id": SEED_SIGNAL_ID, "symbol": "BTC/USDT",
                "source_type": "ai_research", "side": "long", "entry_price": 94200.0, "current_price": 96480.0,
                "stop_loss": 91500.0, "take_profit": 102000.0, "size_usdt": 12000.0,
                "status": "open", "pnl_pct": 2.43, "pnl_usdt": 291.7, "opened_at": _iso_now(),
            },
            {
                "id": "paper-pos-eth-002", "signal_id": ETH_SIGNAL_ID, "symbol": "ETH/USDT",
                "source_type": "ai_research", "side": "short", "entry_price": 3480.0, "current_price": 3380.0,
                "stop_loss": 3620.0, "take_profit": 3050.0, "size_usdt": 8000.0,
                "status": "open", "pnl_pct": 2.87, "pnl_usdt": 229.9, "opened_at": _iso_now(),
            },
            {
                "id": "paper-pending-sol-003", "signal_id": SOL_SIGNAL_ID, "symbol": "SOL/USDT",
                "source_type": "limit_follow", "side": "long", "entry_price": 205.5, "current_price": 211.2,
                "stop_loss": 198.0, "take_profit": 232.0, "size_usdt": 3000.0,
                "status": "pending", "pnl_pct": 0.0, "pnl_usdt": 0.0, "opened_at": _iso_now(),
            },
        ]

        self.broker_positions = [
            {
                "provider": "okx", "symbol": "BTC/USDT", "side": "long", "qty": 0.5,
                "avg_entry_price": 93100.0, "current_price": 96480.0, "unrealized_pnl": 1690.0,
                "market_value": 48240.0, "pos_side": "long", "mgn_mode": "cross", "lever": 3.0,
                "liq_price": 64200.0, "mode": "live",
            },
            {
                "provider": "okx", "symbol": "ETH/USDT", "side": "short", "qty": 2.0,
                "avg_entry_price": 3510.0, "current_price": 3380.0, "unrealized_pnl": 260.0,
                "market_value": 6760.0, "pos_side": "short", "mgn_mode": "isolated", "lever": 5.0,
                "liq_price": 4010.0, "mode": "live",
            },
        ]

        self.broker_orders = [
            {
                "provider": "okx", "order_id": "ord-live-1001", "symbol": "SOL/USDT", "side": "buy",
                "order_type": "limit", "qty": 20.0, "filled_qty": 0.0, "limit_price": 198.5,
                "status": "open", "submitted_at": _iso_now(), "td_mode": "cross", "pos_side": "net",
            },
            {
                "provider": "okx", "order_id": "ord-live-0999", "symbol": "BTC/USDT", "side": "buy",
                "order_type": "market", "qty": 0.5, "filled_qty": 0.5, "limit_price": 93100.0,
                "status": "filled", "submitted_at": _iso_now(),
            },
        ]

        self.alerts = [
            {
                "id": 101, "symbol": "BTC/USDT", "condition_type": "price_above", "threshold": 100000.0,
                "enabled": True, "trigger_count": 0, "note": "突破十万整数关口提醒",
                "channels": ["inbox"], "cooldown_minutes": 30, "created_at": _iso_now(),
            },
            {
                "id": 102, "symbol": "ETH/USDT", "condition_type": "rsi_below", "threshold": 30.0,
                "enabled": False, "trigger_count": 2, "note": "超买回吐观察",
                "channels": ["inbox"], "cooldown_minutes": 60, "created_at": _iso_now(),
            },
        ]

        self.deployments = [
            {
                "id": 11, "name": "BTC 趋势突破 4H", "symbols": ["BTC/USDT"], "timeframe": "4h",
                "broker_provider": "paper", "execution_mode": "paper", "engine_driver": "native_oms",
                "status": "running", "capital_budget": 20000.0, "risk_per_trade_pct": 1.0,
                "stop_loss_pct": 2.5, "take_profit_pct": 6.5, "last_signal": "long",
                "last_evaluated_at": "09:45:00", "total_orders": 18, "realized_pnl": 1420.5, "unrealized_pnl": 291.7,
            },
            {
                "id": 12, "name": "ETH 均值回归 1H", "symbols": ["ETH/USDT"], "timeframe": "1h",
                "broker_provider": "paper", "execution_mode": "paper", "engine_driver": "native_oms",
                "status": "paused", "capital_budget": 12000.0, "risk_per_trade_pct": 0.8,
                "stop_loss_pct": 2.0, "take_profit_pct": 4.5, "last_signal": "flat",
                "last_evaluated_at": "09:40:00", "total_orders": 31, "realized_pnl": -180.2, "unrealized_pnl": 0.0,
            },
            {
                "id": 21, "name": "OKX 实盘趋势跟随", "symbols": ["BTC/USDT", "ETH/USDT"], "timeframe": "4h",
                "broker_provider": "okx", "execution_mode": "live", "status": "running",
                "capital_budget": 30000.0, "risk_per_trade_pct": 0.5, "stop_loss_pct": 2.2,
                "take_profit_pct": 5.8, "last_signal": "long", "total_orders": 9, "realized_pnl": 860.0, "unrealized_pnl": 1690.0,
            },
            {
                "id": 22, "name": "券商模拟盘网格 (broker_demo)", "symbols": ["SOL/USDT"], "timeframe": "15m",
                "broker_provider": "okx", "execution_mode": "broker_demo", "status": "running",
                "capital_budget": 10000.0, "risk_per_trade_pct": 0.6, "total_orders": 42,
                "realized_pnl": 312.4, "unrealized_pnl": 0.0,
            },
        ]

        self.runs = [
            {"id": "a1b2c3d4-1111-4abc-8def-0123456789ab", "mode": "paper", "status": "completed", "created_at": _iso_now()},
            {"id": "a1b2c3d4-2222-4abc-8def-0123456789ab", "mode": "paper", "status": "completed", "created_at": _iso_now()},
            {"id": "b2c3d4e5-3333-4abc-8def-0123456789ab", "mode": "live", "status": "completed", "created_at": _iso_now()},
        ]
        self.ledger = [
            {"id": "ev-1", "event_type": "signal_generated", "source_system": "strategy_engine", "event_time": _iso_now(), "normalized_payload": {"summary": "BTC/USDT 4h 动量共振信号生成，评分 87"}},
            {"id": "ev-2", "event_type": "risk_approved", "source_system": "risk_guard", "event_time": _iso_now(), "normalized_payload": {"summary": "风控校验通过：单笔风险 1.0% R，组合敞口正常"}},
            {"id": "ev-3", "event_type": "order_filled", "source_system": "paper_broker", "event_time": _iso_now(), "normalized_payload": {"summary": "模拟成交 BTC/USDT 买入 0.127 枚 @ 94,200"}},
        ]

        self.research_runs = [
            {"id": 903, "symbol": "BTC/USDT", "asset_type": "crypto", "status": "completed", "rating": "看多", "confidence": 0.86, "final_decision": "突破回踩做多，目标 104,500，止损 93,100", "provider": "openai", "model": "gpt-5", "created_at": _iso_now()},
            {"id": 902, "symbol": "ETH/USDT", "asset_type": "crypto", "status": "completed", "rating": "中性偏多", "confidence": 0.74, "final_decision": "等待 3,380 支撑确认后分批建仓", "provider": "anthropic", "model": "claude-sonnet", "created_at": _iso_now()},
        ]

        self.journal_trades = [
            _make_journal_trade("paper-trade-01", "paper", "BTC/USDT", "long", 91800, 95120, 434.5, 3.62, "突破回踩", [], "严格执行 1R 止损，止盈分批落袋。"),
            _make_journal_trade("paper-trade-02", "paper", "SOL/USDT", "short", 218.4, 211.0, 162.0, 3.39, "假突破反转", [], "信号与资金费率共振。"),
            _make_journal_trade("paper-trade-03", "paper", "ETH/USDT", "long", 3560, 3492, -118.4, -1.91, "追高入场", ["FOMO 追高", "未等回踩"], "未等待 15m 结构确认提前入场，下次严格按 trigger 执行。"),
            _make_journal_trade("live-trade-01", "live", "BTC/USDT", "long", 90200, 94850, 1245.0, 5.16, "日线趋势延续", [], "实盘小仓验证信号，滑点可控。"),
            _make_journal_trade("live-trade-02", "live", "DOGE/USDT", "short", 0.42, 0.436, -86.5, -3.8, "逆势摸顶", ["逆势交易"], "避免在强动量中左侧做空。"),
        ]

    # ---- Shared builders ----

    def active_locks(self) -> list[dict]:
        locks = []
        if self.manual_blocked:
            locks.append({"lock": "manual_block", "reason": self.manual_reason, "tenant_id": 1})
        if self.emergency_locked:
            locks.append({"lock": "emergency_stop", "reason": "manual_emergency_stop", "tenant_id": 1})
        return locks

    def risk_overview(self) -> dict:
        state = "emergency_locked" if self.emergency_locked else ("restricted" if self.manual_blocked else "normal")
        return {
            "state": state,
            "reason_codes": ["manual_block"] if self.manual_blocked else [],
            "account_state": state if state != "normal" else "normal",
            "emergency_locked": self.emergency_locked,
            "active_locks": self.active_locks(),
            "available_actions": [
                {"type": "block_new_entries", "enabled": True, "label": "禁止新开仓", "confirm_required": True},
            ],
            "guards": [
                {"key": "daily_loss", "label": "日亏损护栏", "current_value": 0.8, "limit_value": 3.0, "remaining_pct": 0.73, "status": "healthy", "reason_codes": []},
                {"key": "max_drawdown", "label": "最大回撤护栏", "current_value": 2.4, "limit_value": 12.0, "remaining_pct": 0.80, "status": "healthy", "reason_codes": []},
                {"key": "consecutive_losses", "label": "连续亏损熔断", "current_value": 1, "limit_value": 5, "remaining_pct": 0.80, "status": "healthy", "reason_codes": []},
                {"key": "correlation_exposure", "label": "相关性敞口", "current_value": 0.68, "limit_value": 0.85, "remaining_pct": 0.20, "status": "warning", "reason_codes": ["correlation_elevated"]},
            ],
        }

    def risk_rules(self) -> dict:
        return {
            "daily_loss_limit": 3.0,
            "weekly_loss_limit": 7.5,
            "consecutive_losses_limit": 5,
            "max_drawdown": 12.0,
            "correlation_threshold": 0.85,
            "kill_switch": {"threshold": 15.0, "active": self.emergency_locked},
        }

    def settings(self) -> dict:
        return {
            "id": 1, "user_id": 1, "theme": self.theme, "language": self.language,
            "notifications_enabled": True, "default_exchange": "okx",
            "default_market": "crypto", "risk_tolerance": "moderate",
        }

    def paper_account(self) -> dict:
        open_pos = [p for p in self.paper_positions if p["status"] == "open"]
        pending = [p for p in self.paper_positions if p["status"] == "pending"]
        upnl = sum(_num(p.get("pnl_usdt")) for p in open_pos)
        used = sum(_num(p.get("size_usdt")) for p in open_pos)
        return {
            "provider": "paper", "mode": "paper", "currency": "USD",
            "starting_equity": 100000.0, "equity": 104850.5 + upnl,
            "cash": max(0.0, 104850.5 - used), "buying_power": 209701.0,
            "margin_buying_power_2x": 209701.0, "day_trade_buying_power_4x": 419402.0,
            "used_margin": used, "frozen_margin": 0.0,
            "realized_pnl": 4850.5, "unrealized_pnl": upnl, "total_pnl": 4850.5 + upnl,
            "open_count": len(open_pos), "pending_count": len(pending), "closed_count": 18, "win_rate_pct": 63.6,
        }

    def journal_overview(self, mode: str) -> dict:
        normalized = "live" if mode.lower() == "live" else "paper"
        trades = [t for t in self.journal_trades if t["account_mode"] == normalized]
        realized = sum(_num(t.get("pnl_usd")) for t in trades)
        wins = sum(1 for t in trades if _num(t.get("pnl_usd")) > 0)
        base_equity = 104850.5 if normalized == "paper" else 83240.75
        win_rate = (wins / len(trades) * 100.0) if trades else 0.0
        curve = []
        cal = []
        for i in range(30):
            d = _date_str(i - 29)
            step = float(i)
            v = base_equity - 4200 + step * 140 + math.sin(step * 0.7) * 380
            curve.append({
                "date": d, "total_equity_usd": round(v, 2),
                "paper_equity_usd": round(v if normalized == "paper" else v * 0.6, 2),
                "broker_equity_usd": round(v if normalized == "live" else v * 0.4, 2),
                "daily_pnl_usd": round(120 + math.cos(step) * 90, 2),
                "drawdown_pct": round(1.8 + abs(math.sin(step * 0.4)) * 1.2, 2),
            })
            if i % 2 == 0:
                p = round(120 + math.cos(step) * 90, 2)
                cal.append({"date": d, "pnl_usd": p, "trades": 2, "wins": 1 if p > 0 else 0})
        return {
            "summary": {
                "total_equity_usd": base_equity,
                "broker_equity_usd": base_equity if normalized == "live" else base_equity * 0.4,
                "paper_equity_usd": base_equity if normalized == "paper" else base_equity * 0.6,
                "daily_pnl_usd": 286.4, "drawdown_pct": 2.4,
                "closed_trades": len(trades), "win_rate_pct": win_rate, "total_realized_pnl_usd": round(realized, 2),
            },
            "equity_curve": curve,
            "calendar_pnl": cal,
            "trades": trades,
        }

    def make_paper_position_from_signal(self, sig: dict, size_usdt: float, force_open: bool) -> dict:
        is_short = sig.get("direction") == "short"
        entry = _num(sig.get("entry_price"), 100.0)
        return {
            "id": str(uuid.uuid4()), "signal_id": sig.get("id", ""), "symbol": sig.get("symbol", ""),
            "source_type": "signal_follow", "side": "short" if is_short else "long",
            "entry_price": entry, "current_price": entry,
            "stop_loss": _num(sig.get("stop_loss")), "take_profit": _num(sig.get("take_profit")),
            "size_usdt": size_usdt, "status": "open" if force_open else "pending",
            "pnl_pct": 0.0, "pnl_usdt": 0.0, "opened_at": _iso_now(),
        }

    # ---- Router: returns (status_code, payload) ----

    def route(self, method: str, raw_path: str, body: dict, form: dict) -> tuple[int, object]:
        parsed = urlparse(raw_path)
        path = parsed.path
        query = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
        parts = [p for p in path.split("/") if p]

        with self.lock:
            # Auth & settings
            if path in ("/health",):
                if method == "GET":
                    return 200, {"status": "ok"}
            if path in ("/auth/login", "/auth/register") and method == "POST":
                return 200, {
                    "access_token": "preview-jwt-token",
                    "refresh_token": "preview-refresh-token",
                    "token_type": "bearer",
                    "user": {"id": 1, "username": "quant", "name": "AlphaLoop Quant", "email": "ios@example.com", "role": "admin"},
                }
            if path == "/auth/refresh" and method == "POST":
                return 200, {"access_token": "preview-jwt-token-2", "refresh_token": "preview-refresh-token", "token_type": "bearer"}
            if path == "/auth/logout" and method == "POST":
                return 200, {"status": "ok"}
            if path == "/auth/ws-ticket" and method == "POST":
                return 200, {"ticket": "preview-ticket"}
            if path == "/auth/me" and method == "GET":
                return 200, {"id": 1, "username": "quant", "name": "AlphaLoop Quant", "email": "ios@example.com", "role": "admin", "is_active": True}
            if path == "/auth/tenant" and method == "GET":
                return 200, {"id": 1, "name": "AlphaLoop Capital", "slug": "alphaloop", "role": "owner", "plan": "pro"}
            if path == "/auth/settings":
                if method == "GET":
                    return 200, self.settings()
                if method == "PUT":
                    if isinstance(body.get("language"), str):
                        self.language = body["language"]
                    if isinstance(body.get("theme"), str):
                        self.theme = body["theme"]
                    return 200, self.settings()

            # Risk & emergency
            if path in ("/api/risk/overview", "/api/v2/risk/overview") and method == "GET":
                return 200, self.risk_overview()
            if path in ("/api/risk/rules", "/api/v2/risk/rules"):
                if method == "PUT":
                    ks = body.get("kill_switch")
                    if isinstance(ks, dict) and isinstance(ks.get("active"), bool):
                        self.emergency_locked = ks["active"]
                    elif isinstance(body.get("kill_switch_active"), bool):
                        self.emergency_locked = body["kill_switch_active"]
                return 200, self.risk_rules()
            if path == "/api/risk/block-new-entries" and method == "POST":
                self.manual_blocked = True
                self.manual_reason = body.get("reason") or "manual"
                return 200, {"status": "blocked", "active_locks": self.active_locks()}
            if path == "/api/risk/unblock" and method == "POST":
                self.manual_blocked = False
                return 200, {"status": "ok", "active_locks": self.active_locks()}
            if path == "/api/v2/emergency/stop" and method == "POST":
                self.emergency_locked = True
                self.manual_blocked = True
                self.manual_reason = body.get("reason") or "emergency_stop"
                for r in self.runs:
                    if r["status"] == "running":
                        r["status"] = "stopped"
                for d in self.deployments:
                    if d["execution_mode"] != "paper" and d["status"] == "running":
                        d["status"] = "paused"
                return 200, {
                    "stopped_runs": [r["id"] for r in self.runs if r["mode"] != "paper"],
                    "ledger_event_ids": [],
                    "message": "已触发全局急停：策略运行已停止并锁定新开仓",
                    "active_locks": self.active_locks(),
                }
            if path == "/api/v2/emergency/resume" and method == "POST":
                self.emergency_locked = False
                self.manual_blocked = False
                return 200, {"status": "resumed", "stopped_runs": [], "message": "resumed", "active_locks": self.active_locks()}

            # Signals
            if path.startswith("/api/v2/signals"):
                return self._route_signals(method, path, parts, query, body)

            # Brokers
            if path.startswith("/api/v2/brokers"):
                return self._route_brokers(method, path, parts, body)

            # Alerts
            if path.startswith("/api/v2/alerts-v2"):
                return self._route_alerts(method, parts, body)

            # Deployments & runs
            if path.startswith("/api/v2/execution/deployments"):
                return self._route_deployments(method, parts)

            if path == "/api/v2/strategy-runs" and method == "GET":
                return 200, {"items": self.runs, "total": len(self.runs)}
            if len(parts) == 5 and parts[:3] == ["api", "v2", "strategy-runs"] and parts[4] == "ledger" and method == "GET":
                return 200, {"items": self.ledger, "total": len(self.ledger)}

            # Journal
            if path == "/api/v2/journal/overview" and method == "GET":
                return 200, self.journal_overview(query.get("account_mode", "paper"))
            if path == "/api/v2/journal/entries" and method == "POST":
                ref = str(body.get("trade_ref") or "")
                for t in self.journal_trades:
                    if t["trade_ref"] == ref:
                        t["setup_tag"] = body.get("setup_tag")
                        t["mistake_tags"] = body.get("mistake_tags") if isinstance(body.get("mistake_tags"), list) else []
                        t["notes"] = str(body.get("notes") or "")
                return 200, {"status": "ok", "trade_ref": ref}

            # AI Research
            if path == "/api/ai-research/runs" and method == "GET":
                return 200, {"items": self.research_runs, "total": len(self.research_runs)}
            if path == "/api/ai-research/v2/runs" and method == "POST":
                sym = str(body.get("symbol") or "BTC/USDT").upper()
                item = {
                    "id": self.next_research_id, "symbol": sym, "asset_type": "crypto",
                    "status": "running", "rating": "BUY", "confidence": 0.81,
                    "final_decision": "偏多结构延续，等待回踩确认入场",
                    "provider": "openai", "model": "gpt-5", "created_at": _iso_now(),
                }
                self.next_research_id += 1
                self.research_runs.insert(0, item)
                return 200, item
            if len(parts) == 6 and parts[:4] == ["api", "ai-research", "v2", "runs"] and parts[5] == "execute" and method == "POST":
                for item in self.research_runs:
                    if item["id"] == _int(parts[4], -1):
                        item["status"] = "running"
                return 202, {"status": "accepted", "accepted": True, "message": "Research execution queued"}

            # Market data, scanner, radar, news
            if path == "/api/v2/trace/candles" and method == "GET":
                symbol = query.get("symbol", "BTC/USDT")
                tf = query.get("timeframe", "15m")
                return 200, {"symbol": symbol, "timeframe": tf, "candles": _candles(symbol, tf)}
            if path == "/api/markets/tape" and method == "GET":
                return 200, {
                    "state": "live",
                    "items": [
                        {"symbol": "BTC/USDT", "last": 96480.0, "change_pct": 3.42},
                        {"symbol": "ETH/USDT", "last": 3380.0, "change_pct": 2.15},
                        {"symbol": "SOL/USDT", "last": 211.2, "change_pct": -1.86},
                        {"symbol": "NVDA", "last": 141.2, "change_pct": 1.64},
                        {"symbol": "ARB/USDT", "last": 1.18, "change_pct": 6.8},
                    ],
                }
            if path == "/api/v2/scanner/snapshot" and method == "GET":
                return 200, self._scanner_snapshot()
            if path == "/api/v2/scanner/scan" and method == "POST":
                return 200, self._scanner_scan(str(body.get("preset_id") or "volume_surge"))
            if path in ("/api/v2/manipulation/radar", "/api/manipulation/radar") and method == "GET":
                return 200, {
                    "active_cases": [
                        {"id": "radar-case-1", "symbol": "TRB/USDT", "manipulation_type": "pump_dump", "lifecycle_stage": "distribution", "confidence": 0.84, "trading_signal_action": "avoid_long"},
                        {"id": "radar-case-2", "symbol": "PEPE/USDT", "manipulation_type": "wash_trading", "lifecycle_stage": "detected", "confidence": 0.61, "trading_signal_action": "reduce_size"},
                    ],
                    "total_active": 2,
                    "high_risk_symbols": ["TRB/USDT", "PEPE/USDT"],
                }
            if path == "/api/v2/hotspots/ai-digest" and method == "GET":
                return 200, self._news_digest()

            return 404, {"detail": f"Preview mock route not found: {method} {path}"}

    def _route_signals(self, method: str, path: str, parts: list[str], query: dict, body: dict) -> tuple[int, object]:
        if path == "/api/v2/signals/paper-positions" and method == "GET":
            status_filter = (query.get("status") or "").lower()
            if status_filter in ("", "all"):
                lst = list(self.paper_positions)
            else:
                lst = [p for p in self.paper_positions if str(p["status"]).lower() == status_filter]
            return 200, {"positions": lst, "total": len(lst)}

        if path == "/api/v2/signals" and method == "GET":
            lst = [s for s in self.signals if s.get("status") != "archived"]
            sym = query.get("symbol")
            if sym:
                needle = sym.upper().replace("-", "/")
                lst = [s for s in lst if str(s["symbol"]).upper().replace("-", "/") == needle]
            direction = query.get("direction")
            if direction:
                lst = [s for s in lst if s.get("direction") == direction.lower()]
            return 200, lst

        if path == "/api/v2/signals/auto-discover" and method == "POST":
            new_signal = _make_signal(
                str(uuid.uuid4()).lower(), "ARB/USDT", "long", 0.78, 1.18, 1.09, 1.36,
                "L2 板块资金轮动加速，ARB 突破周线级别底部平台。",
                "链上桥接资金净流入连续 5 日为正，生态 TVL 创新高。", "medium",
            )
            self.signals.insert(0, new_signal)
            opened = 0
            if body.get("open_paper") is True:
                self.paper_positions.insert(0, self.make_paper_position_from_signal(new_signal, 1000.0, True))
                opened = 1
            return 200, {"created_count": 1, "paper_opened": opened, "signals": [new_signal]}

        if len(parts) < 4 or parts[:3] != ["api", "v2", "signals"]:
            return 404, {"detail": f"Unknown signals route {method} {path}"}
        signal_id = parts[3]

        if len(parts) == 4 and method == "GET":
            sig = next((s for s in self.signals if s["id"] == signal_id), None)
            if sig is None:
                return 404, {"detail": f"Signal {signal_id} not found"}
            return 200, sig

        if len(parts) == 5:
            action = parts[4]
            if action == "close-paper" and method == "POST":
                for idx, pos in enumerate(self.paper_positions):
                    if pos["status"] == "open" and (pos.get("signal_id") == signal_id or pos["id"] == signal_id):
                        current = _num(pos.get("current_price"), _num(pos.get("entry_price")))
                        pos["status"] = "closed"
                        pos["exit_price"] = current
                        pos["exit_reason"] = body.get("reason") or "manual_close"
                        pos["closed_at"] = _iso_now()
                        return 200, pos
                return 404, {"detail": f"No open paper position for signal {signal_id}"}

            if action == "observe-paper" and method == "POST":
                sig = next((s for s in self.signals if s["id"] == signal_id), None)
                if sig is None:
                    return 404, {"detail": f"Signal {signal_id} not found"}
                size = _num(body.get("size_usdt"), 1000.0)
                if not any(p.get("signal_id") == signal_id and p["status"] == "open" for p in self.paper_positions):
                    self.paper_positions.insert(0, self.make_paper_position_from_signal(sig, size, True))
                sig["status"] = "paper_observing"
                return 200, sig

            if action == "archive" and method == "POST":
                sig = next((s for s in self.signals if s["id"] == signal_id), None)
                if sig is None:
                    return 404, {"detail": f"Signal {signal_id} not found"}
                sig["status"] = "archived"
                return 200, sig

            if action == "push-order-ticket" and method == "POST":
                sig = next((s for s in self.signals if s["id"] == signal_id), None)
                if sig is None:
                    return 404, {"detail": f"Signal {signal_id} not found"}
                entry = _num(sig.get("entry_price"))
                is_short = sig.get("direction") == "short"
                return 200, {
                    "sent": True,
                    "inbox_recorded": True,
                    "ticket": {
                        "symbol": sig.get("symbol", ""),
                        "market_label": "Crypto 永续",
                        "side_label": "做空 Sell" if is_short else "做多 Buy",
                        "limit_price": entry,
                        "reference_price": entry,
                        "stop_loss": _num(sig.get("stop_loss")),
                        "take_profit": _num(sig.get("take_profit")),
                        "qty_label": "按 1% 风险定仓",
                        "currency_symbol": "$",
                        "estimated_amount": 1000.0,
                    },
                }

        return 404, {"detail": f"Unknown signal subroute {method} {path}"}

    def _route_brokers(self, method: str, path: str, parts: list[str], body: dict) -> tuple[int, object]:
        if method == "GET" and path == "/api/v2/brokers/paper/account":
            return 200, self.paper_account()
        if method == "GET" and path == "/api/v2/brokers/overview":
            return 200, {
                "accounts": [
                    {"provider": "okx", "mode": "live", "account_id": "okx-main", "currency": "USDT", "equity": 58240.75, "cash": 31200.0, "buying_power": 62400.0, "status": "online"},
                    {"provider": "binance", "mode": "demo", "account_id": "bn-demo", "currency": "USDT", "equity": 25000.0, "cash": 25000.0, "buying_power": 25000.0, "status": "demo"},
                ],
                "positions": self.broker_positions,
                "orders": self.broker_orders,
                "errors": [],
            }
        if method == "GET" and path == "/api/v2/brokers/status":
            return 200, {
                "market_capabilities": [
                    {"market_id": "crypto", "label": "加密货币", "auto_trade_supported": True, "has_auto_broker": True, "active_mode": "auto_broker", "mode_label": "支持 1x–20x 合约与现货 API 自动执行", "currency_symbol": "$"},
                    {"market_id": "us_stock", "label": "美股", "auto_trade_supported": True, "has_auto_broker": True, "active_mode": "auto_broker", "mode_label": "支持现金 1x / 隔夜融资 2x / 日内 4x", "currency_symbol": "$"},
                    {"market_id": "a_share", "label": "A 股", "auto_trade_supported": False, "has_auto_broker": False, "active_mode": "signal_push", "mode_label": "结构化整百股挂单推送 + 跟踪止损闭环", "currency_symbol": "¥"},
                ],
            }
        if method == "POST" and path == "/api/v2/brokers/position-size":
            entry = _num(body.get("entry_price"))
            sl = _num(body.get("stop_loss"))
            tp_raw = body.get("take_profit")
            tp = _num(tp_raw) if tp_raw is not None else None
            equity = _num(body.get("account_equity"), 10000.0)
            risk_pct = _num(body.get("risk_pct"), 1.0)
            lev = _num(body.get("leverage"), 1.0)
            dist = abs(entry - sl)
            qty = (equity * risk_pct / 100.0) / dist if dist > 0 else 0.0
            result = {
                "symbol": body.get("symbol", ""), "market": "crypto",
                "side": body.get("side", "buy"), "entry_price": entry, "stop_loss": sl,
                "risk_budget": equity * risk_pct / 100.0,
                "stop_distance_pct": (dist / entry * 100.0) if entry > 0 else 0.0,
                "recommended_qty": qty, "notional_value": qty * entry,
                "equity_utilization_pct": (qty * entry / equity * 100.0) if equity > 0 else 0.0,
                "leverage": lev, "lot_rule": "crypto step 0.00000001", "warnings": [],
            }
            if tp is not None:
                result["take_profit"] = tp
                result["reward_risk_ratio"] = abs(tp - entry) / dist if dist > 0 else 0.0
            return 200, result
        if method == "POST" and path == "/api/v2/brokers/signal-push/send-digest":
            return 200, {"status": "ok", "sent": True, "message": "每日摘要已推送"}
        if method == "POST" and path == "/api/v2/brokers/orders":
            return self._place_broker_order(body)

        if method == "DELETE" and len(parts) == 6 and parts[:4] == ["api", "v2", "brokers", "orders"]:
            if parts[4] == "paper":
                pos_id = parts[5]
                before = len(self.paper_positions)
                self.paper_positions = [p for p in self.paper_positions if p["id"] != pos_id]
                if len(self.paper_positions) == before:
                    return 404, {"detail": f"Paper order {pos_id} not found"}
                return 200, {"status": "cancelled"}
            order_id = parts[5]
            self.broker_orders = [o for o in self.broker_orders if o["order_id"] != order_id]
            return 200, {"status": "cancelled"}

        return 404, {"detail": f"Unknown broker route {method} {path}"}

    def _place_broker_order(self, body: dict) -> tuple[int, object]:
        symbol = str(body.get("symbol") or "").upper().strip()
        if not symbol:
            return 422, {"detail": "symbol is required"}
        side = str(body.get("side") or "buy").lower()
        qty = _num(body.get("qty"))
        order_type = str(body.get("order_type") or "market").lower()
        limit_price = body.get("limit_price")
        limit_price_f = _num(limit_price) if limit_price is not None else None
        provider = str(body.get("provider_name") or "paper").lower()
        reduce_only = body.get("reduce_only") is True
        order_id = f"ord-preview-{self.next_order_seq}"
        self.next_order_seq += 1

        if reduce_only:
            target_is_short = side == "buy"
            remaining_positions = []
            for pos in self.broker_positions:
                pos_symbol = str(pos.get("symbol") or "").upper()
                pos_side = str(pos.get("pos_side") or pos.get("side") or "long").lower()
                if pos_symbol == symbol and (pos_side == "short") == target_is_short:
                    left = _num(pos.get("qty")) - qty
                    if left > max(1e-8, _num(pos.get("qty"), 1.0) * 0.001):
                        pos["qty"] = left
                        remaining_positions.append(pos)
                else:
                    remaining_positions.append(pos)
            self.broker_positions = remaining_positions
            return 200, {"order_id": order_id, "status": "filled", "provider": provider}

        if provider == "paper":
            ref_price = limit_price_f or next((_num(s["entry_price"]) for s in self.signals if s["symbol"] == symbol), 100.0)
            sl = _num(body.get("stop_loss"), ref_price * (1.03 if side == "sell" else 0.97))
            tp = _num(body.get("take_profit"), ref_price * (0.92 if side == "sell" else 1.08))
            status = "pending" if order_type == "limit" else "open"
            self.paper_positions.insert(0, {
                "id": str(uuid.uuid4()), "symbol": symbol, "source_type": "manual_order",
                "side": "short" if side == "sell" else "long", "entry_price": ref_price, "current_price": ref_price,
                "stop_loss": sl, "take_profit": tp, "size_usdt": qty * ref_price, "status": status,
                "pnl_pct": 0.0, "pnl_usdt": 0.0, "opened_at": _iso_now(),
            })
            return 200, {"order_id": order_id, "status": "open" if status == "pending" else "filled", "provider": "paper"}

        self.broker_orders.insert(0, {
            "provider": provider, "order_id": order_id, "symbol": symbol, "side": side,
            "order_type": order_type, "qty": qty,
            "filled_qty": qty if order_type == "market" else 0.0,
            "limit_price": limit_price_f if limit_price_f is not None else 0.0,
            "status": "filled" if order_type == "market" else "open",
            "submitted_at": _iso_now(),
        })
        return 200, {"order_id": order_id, "status": "filled" if order_type == "market" else "open", "provider": provider}

    def _route_alerts(self, method: str, parts: list[str], body: dict) -> tuple[int, object]:
        if method == "GET" and len(parts) == 3:
            return 200, {"alerts": self.alerts, "total": len(self.alerts)}
        if method == "POST" and len(parts) == 3:
            sym = str(body.get("symbol") or "").strip().upper()
            if not sym:
                return 422, {"detail": "symbol must not be empty"}
            if body.get("threshold") is None or not isinstance(body.get("threshold"), (int, float)) or isinstance(body.get("threshold"), bool):
                return 422, {"detail": "threshold must be a number"}
            rule = {
                "id": self.next_alert_id,
                "symbol": sym,
                "condition_type": body.get("condition_type") or "price_above",
                "threshold": float(body["threshold"]),
                "enabled": True,
                "trigger_count": 0,
                "note": body.get("note") or "",
                "channels": body.get("channels") if isinstance(body.get("channels"), list) else ["inbox"],
                "cooldown_minutes": _int(body.get("cooldown_minutes"), 30),
                "created_at": _iso_now(),
            }
            self.next_alert_id += 1
            self.alerts.insert(0, rule)
            return 200, rule
        if len(parts) == 4:
            alert_id = _int(parts[3], -1)
            idx = next((i for i, a in enumerate(self.alerts) if a["id"] == alert_id), None)
            if idx is None:
                return 404, {"detail": "Alert not found"}
            if method == "PATCH":
                if isinstance(body.get("enabled"), bool):
                    self.alerts[idx]["enabled"] = body["enabled"]
                return 200, self.alerts[idx]
            if method == "DELETE":
                self.alerts.pop(idx)
                return 200, {"status": "deleted"}
        return 404, {"detail": f"Unsupported alerts route {method}"}

    def _route_deployments(self, method: str, parts: list[str]) -> tuple[int, object]:
        if method == "GET" and len(parts) == 4:
            return 200, {"deployments": self.deployments}
        if method == "POST" and len(parts) == 6 and parts[4].isdigit():
            dep_id = int(parts[4])
            action = parts[5]
            idx = next((i for i, d in enumerate(self.deployments) if d["id"] == dep_id), None)
            if idx is None:
                return 404, {"detail": "Deployment not found"}
            if action not in ALLOWED_DEPLOYMENT_ACTIONS:
                return 422, {"detail": f"Unsupported action {action}"}
            if action == "pause":
                self.deployments[idx]["status"] = "paused"
            elif action == "resume":
                self.deployments[idx]["status"] = "running"
            elif action == "stop":
                self.deployments[idx]["status"] = "stopped"
            elif action == "run-now":
                self.deployments[idx]["last_evaluated_at"] = _iso_now()
            dep = self.deployments[idx]
            return 200, {"deployment": dep, "action": action, "status": dep["status"]}
        return 404, {"detail": "Deployment route not found"}

    @staticmethod
    def _scanner_snapshot() -> dict:
        return {
            "market_id": "crypto",
            "source_mode": "live_scan",
            "total_pairs": 420,
            "l0_eligible_pairs": 96,
            "breadth": {"advancers": 68, "decliners": 24, "unchanged": 4, "advance_ratio_pct": 70.8},
            "items": [
                {"symbol": "PEPE/USDT", "sector_name": "Meme", "price": 0.0000118, "change_24h_pct": 18.4, "quote_volume_24h": 4.2e8, "direction": "long", "score": 91.0},
                {"symbol": "ARB/USDT", "sector_name": "Layer2", "price": 1.18, "change_24h_pct": 6.8, "quote_volume_24h": 2.1e8, "direction": "long", "score": 86.0},
                {"symbol": "BTC/USDT", "sector_name": "Layer1", "price": 96480.0, "change_24h_pct": 3.42, "quote_volume_24h": 3.8e9, "direction": "long", "score": 88.0},
                {"symbol": "ETH/USDT", "sector_name": "Layer1", "price": 3380.0, "change_24h_pct": 2.15, "quote_volume_24h": 2.4e9, "direction": "long", "score": 82.0},
                {"symbol": "SOL/USDT", "sector_name": "Layer1", "price": 211.2, "change_24h_pct": -1.86, "quote_volume_24h": 1.9e9, "direction": "short", "score": 76.0},
            ],
        }

    @staticmethod
    def _scanner_scan(preset_id: str) -> dict:
        return {
            "preset_id": preset_id,
            "market_id": "crypto",
            "hits": [
                {"id": "hit-1", "symbol": "PEPE/USDT", "preset_id": preset_id, "sector_name": "Meme", "direction": "long", "score": 93.5, "last": 0.0000118, "change_24h_pct": 18.4, "tags": ["放量突破", "资金净流入"], "signal_id": SEED_SIGNAL_ID, "detected_at": _iso_now(), "reason": "15m 成交量放大 4.2 倍突破平台", "summary": "15m 成交量放大 4.2 倍突破平台"},
                {"id": "hit-2", "symbol": "ARB/USDT", "preset_id": preset_id, "sector_name": "Layer2", "direction": "long", "score": 87.2, "last": 1.18, "change_24h_pct": 6.8, "tags": ["趋势加速"], "signal_id": ETH_SIGNAL_ID, "detected_at": _iso_now(), "summary": "L2 板块联动走强，OBV 创阶段新高"},
            ],
        }

    @staticmethod
    def _news_digest() -> dict:
        return {
            "state": "ok",
            "total": 4,
            "active_sources": ["coindesk", "theblock", "jin10", "x_kol"],
            "digest": {
                "headline": "BTC 现货 ETF 连续三日净流入超 12 亿美元，风险偏好回升；美联储官员鸽派表态助推风险资产。",
                "market_tone": "bullish",
                "bullish_count": 16,
                "bearish_count": 5,
                "total_analyzed": 24,
                "generated_by": "gpt-5",
                "bullets": [
                    {"theme": "机构资金流", "summary": "美国现货 BTC ETF 单日净流入 5.4 亿美元，创近一月新高。", "sentiment": "bullish", "symbols": ["BTC/USDT"]},
                    {"theme": "宏观利率", "summary": "美元指数回落 0.4%，美债收益率下行利好非美与风险资产。", "sentiment": "bullish", "symbols": ["BTC/USDT", "ETH/USDT"]},
                    {"theme": "山寨分化", "summary": "L2 与 Meme 板块轮动加快，高 FDV 低流通代币解锁压力仍存。", "sentiment": "neutral", "symbols": ["ARB/USDT", "SOL/USDT"]},
                ],
            },
            "timeline": [
                {"id": "news-1", "source": "The Block", "author": "Desk", "title": "Bitcoin ETFs record $540M net inflow as institutional demand accelerates", "url": "https://example.com/news-1", "published_at": _iso_now(), "tickers": ["BTC/USDT"], "sentiment_score": 0.82, "sentiment_label": "bullish", "heat_score": 94.0, "market": "crypto", "ai_takeaway": "现货买盘真实承接增强，回调深度预计有限。"},
                {"id": "news-2", "source": "CoinDesk", "author": "Markets", "title": "Ethereum staking inflows hit three-month high ahead of upgrade", "url": "https://example.com/news-2", "published_at": _iso_now(), "tickers": ["ETH/USDT"], "sentiment_score": 0.68, "sentiment_label": "bullish", "heat_score": 78.0, "market": "crypto", "ai_takeaway": "质押锁定流通盘，中期供给端收缩。"},
                {"id": "news-3", "source": "金十数据", "author": "宏观快讯", "title": "美联储官员：若通胀回落趋势延续，下次会议可考虑降息", "url": "https://example.com/news-3", "published_at": _iso_now(), "tickers": ["BTC/USDT", "NVDA"], "sentiment_score": 0.74, "sentiment_label": "bullish", "heat_score": 88.0, "market": "macro", "ai_takeaway": "流动性预期宽松利好成长股与加密资产估值。"},
                {"id": "news-4", "source": "Tree of Alpha", "author": "Alert", "title": "Multiple low-float tokens see abnormal volume spike", "url": "https://example.com/news-4", "published_at": _iso_now(), "tickers": ["TRB/USDT"], "sentiment_score": -0.35, "sentiment_label": "bearish", "heat_score": 72.0, "market": "crypto", "ai_takeaway": "警惕庄家拉高派发，避免追高。"},
            ],
        }


STATE = MockState()


class PreviewHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[preview-mock] {self.command} {self.path}\n")

    def _json(self, payload: object, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _dispatch(self, method: str) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        body: dict = {}
        form: dict = {}
        if raw:
            ctype = (self.headers.get("Content-Type") or "").lower()
            text = raw.decode("utf-8", errors="replace")
            if "application/x-www-form-urlencoded" in ctype:
                form = {k: v[0] for k, v in parse_qs(text).items() if v}
            else:
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        body = parsed
                except json.JSONDecodeError:
                    form = {k: v[0] for k, v in parse_qs(text).items() if v}
        try:
            status, payload = STATE.route(method, self.path, body, form)
        except Exception as exc:  # pragma: no cover - diagnostic safety
            status, payload = 500, {"detail": f"Preview mock internal error: {exc}"}
        self._json(payload, status)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_PATCH(self) -> None:
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("127.0.0.1", port), PreviewHandler)
    print(f"Preview mock server listening on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()

#!/usr/bin/env python3
"""Lightweight zero-dependency mock server for capturing realistic Xcode 26 iOS Simulator previews."""
from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

NOW_ISO = "2026-12-30T09:50:00+08:00"


def _candles(base: float, count: int = 40) -> list[dict]:
    out = []
    t0 = int(time.time()) - count * 900
    px = base * 0.96
    for i in range(count):
        delta = ((i % 5) - 1.7) * base * 0.0025 + base * 0.0012
        o = round(px, 2)
        c = round(px + delta, 2)
        h = round(max(o, c) + base * 0.002, 2)
        l = round(min(o, c) - base * 0.0018, 2)
        out.append({"time": t0 + i * 900, "open": o, "high": h, "low": l, "close": c, "volume": 1200 + i * 45})
        px = c
    return out


class PreviewHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[preview-mock] {self.command} {self.path}\n")

    def _json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 0:
            self.rfile.read(length)
        path = urlparse(self.path).path
        if path in ("/auth/login", "/auth/register"):
            self._json({
                "access_token": "preview-jwt-token",
                "refresh_token": "preview-refresh-token",
                "token_type": "bearer",
                "user": {"id": 1, "username": "quant", "name": "AlphaLoop Quant", "email": "ios@example.com", "role": "admin"},
            })
            return
        if path == "/auth/ws-ticket":
            self._json({"ticket": "preview-ticket"})
            return
        if path == "/api/v2/brokers/orders":
            self._json({"order_id": "paper-preview-101", "status": "filled", "provider": "paper"})
            return
        self._json({"status": "ok", "sent": True})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            self._json({"status": "ok"})
            return
        if path == "/auth/me":
            self._json({"id": 1, "username": "quant", "name": "AlphaLoop Quant", "email": "ios@example.com", "role": "admin"})
            return
        if path == "/auth/tenant":
            self._json({"id": 1, "name": "AlphaLoop Capital", "slug": "alphaloop", "role": "owner", "plan": "pro"})
            return
        if path == "/api/v2/brokers/paper/account":
            self._json({
                "provider": "paper",
                "mode": "paper",
                "currency": "USD",
                "starting_equity": 100000.0,
                "equity": 124860.42,
                "cash": 68420.0,
                "buying_power": 68420.0,
                "margin_buying_power_2x": 136840.0,
                "day_trade_buying_power_4x": 273680.0,
                "used_margin": 56440.42,
                "frozen_margin": 0.0,
                "realized_pnl": 23534.12,
                "unrealized_pnl": 1326.30,
                "total_pnl": 24860.42,
                "open_count": 3,
                "pending_count": 0,
                "closed_count": 18,
                "win_rate_pct": 68.4,
            })
            return
        if path == "/api/v2/signals/paper-positions":
            self._json({
                "positions": [
                    {
                        "id": "pos-1",
                        "signal_id": "sig-1",
                        "symbol": "BTC/USDT",
                        "source_type": "unified_paper:isolated:3x",
                        "side": "long",
                        "entry_price": 95400.0,
                        "current_price": 98120.0,
                        "stop_loss": 93800.0,
                        "take_profit": 99600.0,
                        "size_usdt": 28600.0,
                        "status": "open",
                        "pnl_pct": 2.85,
                        "pnl_usdt": 815.40,
                        "opened_at": NOW_ISO,
                    },
                    {
                        "id": "pos-2",
                        "signal_id": "sig-2",
                        "symbol": "NVDA",
                        "source_type": "unified_paper:reg_t_2x:2x",
                        "side": "long",
                        "entry_price": 139.20,
                        "current_price": 143.10,
                        "stop_loss": 134.50,
                        "take_profit": 152.00,
                        "size_usdt": 18200.0,
                        "status": "open",
                        "pnl_pct": 2.80,
                        "pnl_usdt": 384.20,
                        "opened_at": NOW_ISO,
                    },
                    {
                        "id": "pos-3",
                        "signal_id": "sig-3",
                        "symbol": "300750.SZ",
                        "source_type": "A股动量轮动 · 1手挂单跟踪",
                        "side": "long",
                        "entry_price": 244.60,
                        "current_price": 249.80,
                        "stop_loss": 236.00,
                        "take_profit": 268.00,
                        "size_usdt": 9640.0,
                        "status": "open",
                        "pnl_pct": 2.13,
                        "pnl_usdt": 126.70,
                        "opened_at": NOW_ISO,
                    },
                    {
                        "id": "pos-c1",
                        "signal_id": "sig-c1",
                        "symbol": "ETH/USDT",
                        "source_type": "unified_paper:isolated:3x",
                        "side": "long",
                        "entry_price": 3280.0,
                        "current_price": 3445.0,
                        "exit_price": 3445.0,
                        "stop_loss": 3180.0,
                        "take_profit": 3440.0,
                        "size_usdt": 12800.0,
                        "status": "closed",
                        "exit_reason": "take_profit",
                        "pnl_pct": 5.03,
                        "pnl_usdt": 643.84,
                        "closed_at": NOW_ISO,
                    },
                    {
                        "id": "pos-c2",
                        "signal_id": "sig-c2",
                        "symbol": "SOL/USDT",
                        "source_type": "操盘雷达 · 吸筹突破",
                        "side": "long",
                        "entry_price": 201.5,
                        "current_price": 213.8,
                        "exit_price": 213.8,
                        "size_usdt": 9500.0,
                        "status": "closed",
                        "exit_reason": "trailing_stop",
                        "pnl_pct": 6.10,
                        "pnl_usdt": 579.50,
                        "closed_at": NOW_ISO,
                    },
                ],
                "total": 5,
            })
            return
        if path == "/api/v2/journal/overview":
            curve = []
            vals = [115200, 116400, 115900, 117800, 118500, 119200, 118700, 120400, 121300, 122100, 123400, 124860.42]
            for i, v in enumerate(vals):
                curve.append({
                    "date": f"2026-12-{18 + i:02d}",
                    "total_equity_usd": v,
                    "paper_equity_usd": v,
                    "broker_equity_usd": 28940.0,
                    "daily_pnl_usd": 640.0 if i % 3 != 0 else -210.0,
                    "drawdown_pct": -0.42,
                })
            self._json({
                "summary": {
                    "total_equity_usd": 124860.42,
                    "broker_equity_usd": 28940.0,
                    "paper_equity_usd": 124860.42,
                    "daily_pnl_usd": 1326.30,
                    "drawdown_pct": -0.42,
                    "closed_trades": 18,
                    "win_rate_pct": 68.4,
                    "total_realized_pnl_usd": 23534.12,
                },
                "equity_curve": curve,
                "calendar_pnl": [
                    {"date": f"2026-12-{20 + i:02d}", "pnl_usd": p, "trades": 2, "wins": 1 if p > 0 else 0}
                    for i, p in enumerate([420, -180, 760, 510, -120, 890, 640, 1120, 380, 1326])
                ],
                "trades": [
                    {
                        "trade_ref": "tr-1",
                        "account_mode": "paper",
                        "symbol": "ETH/USDT",
                        "side": "long",
                        "entry_price": 3280.0,
                        "exit_price": 3445.0,
                        "pnl_usd": 643.84,
                        "pnl_pct": 5.03,
                        "r_multiple": 2.1,
                        "setup_tag": "4H 动量突破",
                        "mistake_tags": [],
                        "notes": "移动止盈精确落袋",
                        "closed_at": NOW_ISO,
                    }
                ],
            })
            return
        if path == "/api/v2/execution/deployments":
            self._json({
                "deployments": [
                    {
                        "id": 1,
                        "name": "BTC 4H 动量突破 V5",
                        "symbols": ["BTC/USDT"],
                        "timeframe": "4h",
                        "broker_provider": "paper",
                        "execution_mode": "paper",
                        "engine_driver": "native_oms",
                        "status": "running",
                        "capital_budget": 30000.0,
                        "risk_per_trade_pct": 1.0,
                        "stop_loss_pct": 2.5,
                        "take_profit_pct": 5.5,
                        "last_evaluated_at": "09:45:00",
                        "last_signal": "LONG HOLD · 移动止损上移至 $95,800",
                        "total_orders": 14,
                        "realized_pnl": 2940.50,
                    },
                    {
                        "id": 2,
                        "name": "美股 AI 龙头趋势",
                        "symbols": ["NVDA", "MSFT"],
                        "timeframe": "1d",
                        "broker_provider": "alpaca",
                        "execution_mode": "paper",
                        "status": "running",
                        "risk_per_trade_pct": 1.0,
                        "total_orders": 9,
                        "realized_pnl": 1820.00,
                    },
                    {
                        "id": 3,
                        "name": "A股核心轮动 T+1",
                        "symbols": ["300750.SZ"],
                        "timeframe": "1d",
                        "broker_provider": "paper",
                        "execution_mode": "paper",
                        "status": "running",
                        "risk_per_trade_pct": 1.0,
                        "total_orders": 6,
                        "realized_pnl": 910.40,
                    },
                ]
            })
            return
        if path == "/api/v2/strategy-runs":
            self._json([{"id": "run-1", "mode": "paper", "status": "running", "created_at": NOW_ISO}])
            return
        if path.startswith("/api/v2/strategy-runs/") and path.endswith("/ledger"):
            self._json([
                {"id": "ev-1", "event_type": "order_filled · BTC/USDT BUY 0.30 @ 95,400", "source_system": "native_oms", "event_time": "09:30:12"},
                {"id": "ev-2", "event_type": "risk_firewall_passed · 1.0R 合规", "source_system": "risk_engine", "event_time": "09:30:10"},
                {"id": "ev-3", "event_type": "dsl_signal_triggered · 4H 放量站上 EMA20", "source_system": "dsl_runner", "event_time": "09:30:08"},
            ])
            return
        if path == "/api/v2/signals":
            self._json([
                {
                    "id": "sig-nvda",
                    "symbol": "NVDA",
                    "direction": "long",
                    "status": "active",
                    "score": 90.0,
                    "confidence": 0.88,
                    "source_type": "ai_research",
                    "timeframe": "1d",
                    "thesis": "台积电 CoWoS 先进封装月产能预期上调 12%，机构暗池持续净买入，日线杯柄放量突破，适合 2x 美股融资顺势跟进。",
                    "created_at": NOW_ISO,
                },
                {
                    "id": "sig-catl",
                    "symbol": "300750.SZ",
                    "direction": "long",
                    "status": "active",
                    "score": 91.0,
                    "confidence": 0.85,
                    "source_type": "market_scanner",
                    "timeframe": "1d",
                    "thesis": "北向与机构主力连续 3 日净抢筹，量比 2.1x 突破 20 日箱体上沿；已按 100 股整数倍核算限价挂单参数。",
                    "created_at": NOW_ISO,
                },
            ])
            return
        if path == "/api/manipulation/radar":
            self._json({
                "active_cases": [
                    {
                        "id": "case-sol",
                        "symbol": "SOL/USDT",
                        "manipulation_type": "吸筹诱空扫损",
                        "lifecycle_stage": "accumulation",
                        "confidence": 0.86,
                        "trading_signal_action": "long_follow",
                    }
                ],
                "total_active": 1,
                "high_risk_symbols": [],
            })
            return
        if path == "/api/ai-research/runs":
            self._json([
                {"id": 42, "symbol": "BTC/USDT", "status": "completed", "rating": "BUY", "final_decision": "BUY", "created_at": NOW_ISO}
            ])
            return
        if path == "/api/v2/hotspots/ai-digest":
            self._json({
                "digest": {
                    "headline": "AI 情报官已提炼 18 条实时快讯 · 盘面情绪偏多共振",
                    "market_tone": "bullish",
                    "bullish_count": 12,
                    "bearish_count": 3,
                    "total_analyzed": 18,
                    "generated_by": "quant_intel_agent",
                    "bullets": [
                        {"theme": "宏观流动性", "summary": "10 年期美债收益率回落 6bps，高弹性科技股与 Crypto 主线同步走强。", "sentiment": "bullish", "symbols": ["BTC", "NVDA"]},
                        {"theme": "链上与算力共振", "summary": "SOL 链上大户 1 小时净提币 $420 万，叠加 CoWoS 产能上修催化。", "sentiment": "bullish", "symbols": ["SOL", "NVDA"]},
                        {"theme": "A 股盘中催化", "summary": "头部动力电池厂 1 月排产环比 +14%，次日 09:15 自动推送核心龙头挂单。", "sentiment": "bullish", "symbols": ["300750.SZ"]},
                    ],
                },
                "timeline": [
                    {
                        "id": "n1",
                        "source": "cryptopanic",
                        "author": "OnChain Wire",
                        "title": "某做市商从交易所提走 19,500 枚 SOL（约 $420 万）至质押地址",
                        "url": "",
                        "published_at": "2026-12-30T09:42:00+08:00",
                        "tickers": ["SOL"],
                        "sentiment_score": 0.78,
                        "sentiment_label": "positive",
                        "heat_score": 91.0,
                        "market": "crypto",
                        "ai_takeaway": "二级市场流通筹码收紧，与操盘雷达吸筹阶段共振，短线偏多。",
                    },
                    {
                        "id": "n2",
                        "source": "news",
                        "author": "Bloomberg Wire",
                        "title": "台积电 Q1 CoWoS 先进封装月产能较此前指引上调 12%",
                        "url": "",
                        "published_at": "2026-12-30T09:18:00+08:00",
                        "tickers": ["NVDA"],
                        "sentiment_score": 0.65,
                        "sentiment_label": "positive",
                        "heat_score": 86.0,
                        "market": "us_stock",
                        "ai_takeaway": "缓解 AI 算力芯片交付瓶颈，NVDA 财报上修概率上升。",
                    },
                    {
                        "id": "n3",
                        "source": "cls_cn",
                        "author": "财联社电报",
                        "title": "头部电池厂 1 月排产调研环比增长 14%，储能海外订单创新高",
                        "url": "",
                        "published_at": "2026-12-30T08:55:00+08:00",
                        "tickers": ["300750.SZ"],
                        "sentiment_score": 0.58,
                        "sentiment_label": "positive",
                        "heat_score": 82.0,
                        "market": "a_share",
                        "ai_takeaway": "触发 A 股核心轮动买点，可通过挂单指令闭环跟踪。",
                    },
                ],
                "total": 3,
                "active_sources": ["cryptopanic", "cls_cn"],
                "state": "healthy",
                "fetched_at": NOW_ISO,
            })
            return
        if path in ("/api/v2/risk/overview", "/api/risk/overview"):
            self._json({
                "state": "normal",
                "account_state": "normal",
                "emergency_locked": False,
                "reason_codes": [],
                "available_actions": [],
                "active_locks": [],
                "guards": [
                    {"id": "daily_loss", "label": "日内亏损预算", "remaining_pct": 0.86},
                    {"id": "max_dd", "label": "账户最大回撤余量", "remaining_pct": 0.91},
                ],
            })
            return
        if path in ("/api/v2/risk/rules", "/api/risk/rules"):
            self._json({
                "daily_loss_limit": 3.0,
                "weekly_loss_limit": 7.5,
                "max_drawdown": 8.0,
                "consecutive_losses_limit": 4,
                "correlation_threshold": 0.75,
                "kill_switch": {"threshold": 10.0, "active": False},
            })
            return
        if path == "/api/v2/brokers/status":
            self._json({
                "market_capabilities": [
                    {"market_id": "crypto", "label": "加密货币", "auto_trade_supported": True, "has_auto_broker": True, "active_mode": "auto_broker", "mode_label": "支持 1x–20x 合约与现货 API 自动执行", "currency_symbol": "$"},
                    {"market_id": "us_stock", "label": "美股", "auto_trade_supported": True, "has_auto_broker": True, "active_mode": "auto_broker", "mode_label": "支持现金 1x / 隔夜融资 2x / 日内 4x", "currency_symbol": "$"},
                    {"market_id": "a_share", "label": "A 股", "auto_trade_supported": False, "has_auto_broker": False, "active_mode": "signal_push", "mode_label": "结构化整百股挂单推送 + 跟踪止损闭环", "currency_symbol": "¥"},
                ]
            })
            return
        if path == "/api/v2/trace/candles":
            self._json({"symbol": "SOL/USDT", "timeframe": "15m", "candles": _candles(214.6)})
            return
        self._json({})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("127.0.0.1", port), PreviewHandler)
    print(f"Preview mock server listening on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()

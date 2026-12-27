---
title: AlphaLoop V3 Unified Product & Multi-Asset Execution Architecture
date: 2026-12-27
status: approved
supersedes:
  - docs/superpowers/specs/2026-12-02-workbench-4plus1-hotspots-design.md
---

# AlphaLoop V3 Unified Product & Multi-Asset Execution Architecture

## 1. Problem Statement & Core Goals

AlphaLoop (`phosphor-terminal`) has accumulated strong individual capabilities across multi-market data (Crypto / US / HK / A-share), V5 dual-track AI research, Qlib Alpha158 factor modeling, Strategy Rule DSL & visual DAG canvas, manipulation radar, and direct broker adapters (OKX V5, Alpaca, Futu OAuth 2.1 + MCP, LongPort, QMT). However, three structural fractures prevent it from feeling like a cohesive, institutional-grade product:

1. **Product & UX Fragmentation**: Discovery, paper tracking, and low-frequency AI infrastructure config (`Agent Platform`, `RAG Knowledge Base`) are scattered across overlapping tabs without a persistent Active Symbol / Account Mode context or a dedicated post-trade Journal & Attribution workbench.
2. **Three Disconnected Paper Ledgers**: Signal Paper positions, Freqtrade dry-run runs, and direct broker demo accounts operate on disjoint state and accounting rules.
3. **Dual-Track Execution Split-Brain**: Direct broker adapters can only place manual one-off orders while automated strategy execution, reconciliation, and live-readiness gates remain hard-coupled to Crypto-only Freqtrade subprocesses. Meanwhile, all 13 background loops share a single Python worker event loop without SLA isolation or a shared market data bus.

## 2. Target Product Architecture (6 Cohesive Domains + Global Context Bar)

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Global Context Bar: [Market Scope] [Active Symbol + Quick Actions]      │
│                     [Account Mode: Paper / Demo / Live] [Emergency]     │
└─────────────────────────────────────────────────────────────────────────┘
  1. Desk (/)           — Unified live opportunity stream, chart drawer & patrol
  2. Radar (/radar)     — Intraday manipulation anomaly & replay monitor
  3. Research (/research) — Pure Alpha production: AI Deep Dive, Factor Lab, Sentiment
  4. Factory (/factory) — Strategy DSL, Canvas, Unified Backtest, IS/OOS Robustness & Export
  5. Trade (/trade)     — Unified OMS Order Desk (R-Sizer + Bracket), Auto-Deployments, Risk & Readiness
  6. Journal (/journal) — Unified Equity Curve, Calendar PnL, Correlation Matrix, Trade Log, Alerts & Failure Clustering
  7. Settings (/settings) — Connections, AI Engine (Agents/Skills/MCP/RAG), Preferences & Health
```

Backward-compatible URL redirects preserve `/research?tab=agents` -> `/settings?tab=ai-engine&sub=agents`, `/research?tab=rag` -> `/settings?tab=ai-engine&sub=rag`, and `/research?tab=signals` -> `/journal?tab=signals` (while keeping Signal Center accessible from Journal & Desk).

## 3. Unified Multi-Asset Execution Engine (`AlphaLoop Execution Core`)

Rather than introducing a heavy single-tenant external engine (LEAN/.NET or per-tenant NautilusTrader as default), AlphaLoop V3 unifies its native Python async infrastructure behind a single OMS/EMS contract while keeping an optional NautilusTrader sidecar extension boundary for future L2/HFT tiers:

- **`PaperBroker` (`services/providers/categories/cex/paper.py`)**: Standard simulated exchange adapter implementing the exact same broker interface (`get_account`, `list_positions`, `list_orders`, `place_order`, `cancel_order`) backed by persistent DB ledger tables.
- **`LiveDSLStrategyRunner` (`services/live_dsl_runner.py` + `models/live_strategy_deployment.py`)**: Evaluates active tenant `StrategyDeployment` Rule DSLs on multi-asset bar closes, enforces `AccountRiskFirewall` + `RiskRulesService` + `PositionSizer`, and routes real orders directly through `BrokerExecutionService` (OKX / Alpaca / Futu / LongPort / QMT / Paper) with full `ExecutionLedgerEvent` audit trails.
- **`UnifiedReconciler` (`services/unified_reconciler.py`)**: Reconciles positions and drift across both direct brokers and Freqtrade, and allows `LiveReadinessService` to pass exchange/execution checks when a healthy direct broker is configured.

## 4. Institutional Quant Essentials

- **R-Multiple Position Sizer & Bracket Orders** (`services/position_sizer.py`, `POST /api/v2/brokers/position-size`): Computes lot-aligned quantity from Equity, Risk %, Entry, Stop Loss, and Take Profit across Crypto / US / HK / A-share rules (T+1 / 100-share lots / R:R ratio / liquidation estimate).
- **Portfolio Equity Snapshots & Trading Journal** (`models/journal.py`, `services/portfolio_journal_service.py`, `routers/journal.py`): Daily unified USD equity snapshots, calendar PnL heatmap, open-position correlation matrix, trade tagging (setup/mistake tags, MFE/MAE), and source expectancy analytics.
- **Rule-Based Price / Indicator / Drawdown Alert Engine** (`models/price_alert.py`, `services/alert_engine_service.py`, `routers/alerts_v2.py`): Evaluates custom alerts on a background cadence and dispatches through configured DingTalk / WeCom / WxPusher / Telegram / Inbox channels.
- **Backtest Anti-Overfitting Suite** (`services/backtest_robustness_service.py`): Automated In-Sample (70%) vs Out-of-Sample (30%) Walk-Forward comparison, 2D parameter sensitivity grid, and standalone Python strategy code export.

## 5. Backend SLA Isolation & iOS Companion Upgrade

- **Worker Role Split (`WORKER_ROLE=all|exec|data|compute`)**: Decouples latency-sensitive execution/alerts/risk loops (`exec`) from market ingestion (`data`) and heavy CPU backtests/AI research (`compute`).
- **Shared Market Data Bus (`services/market_data_bus.py`)**: Single-flight candle/quote coalescing and short-TTL Redis/in-memory broadcast so concurrent tenant strategies and scanners share exchange requests safely.
- **iOS Companion (`macos-app/AlphaLoopIOS/`)**: Adds AI Research Report reader/launcher (`IOSResearchView`), Signal & Alert approval hub (`IOSSignalsAndAlertsView`), Direct Broker live positions & R-multiple quick order sheet in `IOSExecutionView`, and Face ID / Touch ID biometric gating in `IOSRiskView`.

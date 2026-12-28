# Unified Trading Account Domain, Paper Order Lifecycle & `/trade` Desk Redesign

**Date:** 2026-12-28
**Status:** Approved & In Implementation
**Scope:** Backend (`PaperBrokerService`, `PaperSignalService`, `broker_execution`, `v3_platform`) + Web (`AppSidebar`, `ExecutionCenterPage`, `V3ExecutionToolsPanel`, `CombatTerminalPage`, `QuantPortfolioHero`)

## 1. Problem Statement

1. **Navigation & Account Domain Conflict**:
   - Previously a top `ActiveContextBar` duplicated sidebar navigation links and sat disconnected from the sidebar equity readout.
   - Switching `accountMode` (`paper` / `broker_demo` / `live`) did not update the sidebar equity card, Homepage hero card, or `/trade` default ledger view.
2. **Upside-Down `/trade` Information Hierarchy**:
   - `ExecutionCenterPage` placed `<V3ExecutionToolsPanel />` (~500px tall R-Multiple calculator + Managed Strategy Deployments) above the fold, pushing active positions, open orders, and P&L below the viewport.
   - Paper trading accounts lacked an above-the-fold Account Assets Ribbon (Total Equity, Available Cash, Used/Frozen Margin, Unrealized P&L, Realized P&L, Win Rate, Reset/Adjust Starting Capital).
3. **Incomplete Paper Order Lifecycle**:
   - `PaperBrokerService.place_paper_order` ignored `order_type="limit"` and always filled immediately as `status="open"`.
   - It also inserted `PaperSignalPosition` with a synthetic `signal_id=uuid.uuid4()` without a matching `signal_identity` parent row, which violates PostgreSQL FK constraints under strict enforcement.
   - Users could not submit real pending paper limit orders, see them in "Current Orders", cancel them before fill, or have them auto-fill when market price reaches the limit price.

## 2. Design Decisions

### 2.1 Global Navigation & Account Mode Unification
- Remove the redundant top `ActiveContextBar` from `App.tsx`.
- Consolidate the 3-way Account Mode switcher (`paper` 模拟账本 / `broker_demo` 券商模拟 / `live` 实盘) and the Feedback trigger into `AppSidebar`'s bottom control deck.
- Make the sidebar equity card and Homepage `QuantPortfolioHero` mode-aware:
  - In `paper` mode, display `PaperBrokerAccount` equity, cash, unrealized/realized P&L, and open position count (no cold-start `$0.00` prompt when paper trading is active).
  - In `live` / `broker_demo` mode, display live broker/dashboard equity and readiness progress.

### 2.2 Real Paper Order Lifecycle (Zero DB Migration)
Reuse `PaperSignalPosition.status` (`String(24)`, already indexed & RLS-scoped) with four explicit lifecycle states:
- `pending`: Unfilled limit order awaiting market price trigger (`long`: fills when `live_price <= entry_price`; `short`: fills when `live_price >= entry_price`). Margin is accounted under `frozen_margin`.
- `open`: Active filled position marked-to-market with SL/TP protection. Margin is accounted under `used_margin`.
- `closed`: Settled trade with `exit_price`, `exit_reason`, `pnl_usdt`, `pnl_pct`, `closed_at`.
- `cancelled`: Pending limit order cancelled before fill (`exit_reason="cancelled"`, `closed_at` set, `pnl_usdt=0`).

Additional backend invariants:
- Always create a `SignalIdentity` row before inserting a standalone `PaperSignalPosition` from `PaperBrokerService.place_paper_order` so PostgreSQL FK integrity holds.
- Support `DELETE /api/v2/brokers/orders/paper/{order_id}` to cancel a `pending` paper limit order.
- Persist tenant-scoped starting capital in `system_settings` (`paper_account.starting_equity.tenant.<tid>`, default `$100,000.00`) and expose `POST /api/v2/brokers/paper/account/reset` to adjust starting capital and optionally archive/clear existing paper rows.
- Upgrade `PaperSignalService.refresh_open_positions` and `list_positions(..., refresh_prices=True)` to evaluate both `pending` limit fills and `open` mark-to-market + SL/TP triggers.

### 2.3 Standard 2/3 + 1/3 Trading Terminal Layout on `/trade`
1. **Top Unified Account Assets & P&L Banner** (mode-aware):
   - Total Equity, Available Cash / Buying Power, Used + Frozen Margin, Unrealized P&L, Realized P&L, Win Rate, Refresh Prices, and Paper Capital Reset modal trigger (when in `paper` mode).
2. **Left 2/3 Main Ledger (4 Tabs)**:
   - `当前持仓`: Mode-aware open positions (paper positions in `paper` mode; live + direct broker positions in `broker_demo`/`live` mode, with quick cross-mode indicator).
   - `当前委托 / 挂单`: Pending paper limit orders (with 1-click **撤单**), active paper SL/TP conditional protection orders, and live/broker open orders (with cancel).
   - `成交与盈亏明细`: Complete settlement history of closed & cancelled paper trades (entry/exit price, realized P&L, exit reason, settlement time) plus win-rate summary.
   - `策略托管`: Relocated Managed Multi-Asset Automated DSL Strategy Deployments + NautilusTrader bundle export + legacy running strategy sessions.
3. **Right 1/3 Quick Order Ticket & Governance Rail**:
   - Unified Quick Order Ticket supporting `市价单` and `限价挂单`, direction (`做多`/`做空`), amount/qty, limit price, SL/TP, and an inline collapsible **R-Multiple Position Sizer** that auto-populates quantity and SL/TP. Automatically routes to `paper` in `paper` mode and direct broker in `broker_demo`/`live` mode.
   - Compact Governance & Multi-Market Routing card (Readiness gate, Risk Firewall, A-Share / non-auto signal push settings).

### 2.4 Homepage `+模拟` Fast Order Flow
- Clicking `+模拟` on Homepage opens a minimal, pre-filled Quick Paper Order modal (`$1,000` notional, live price, `-5% SL / +10% TP`, `市价立即开仓` / `限价挂单` toggle) so users can confirm in one click or customize amount/limit price immediately.

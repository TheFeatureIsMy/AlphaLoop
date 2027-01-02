# Personal-First Direction & OSS Integration Roadmap

> Status: Accepted · Date: 2027-01-02
> Supersedes: the **multi-tenant SaaS product direction** in `2026-11-15-web-ios-first-architecture-design.md` and `2026-11-15-multi-client-saas-architecture-design.md`
> Keeps: Web + iOS as the client surfaces, remote FastAPI server, Strategy DSL, risk firewall, ledger/reconciliation, emergency stop

## 0. Decision

AlphaLoop is a **single-user, personal** quant platform. Multi-tenant SaaS is not a goal.

Success is measured by: alpha quality × execution safety ÷ maintenance time. We own the
control plane and outsource the research substrate to mature open-source projects behind
sidecars/adapters.

## 1. Own vs. outsource

**Owned (keep polishing):** Strategy DSL → overfitting gate → deterministic position sizing →
`AccountRiskFirewall` + emergency stop → one crypto execution engine (Freqtrade) →
ledger/reconciliation → Web + iOS cockpit / daily decision card.

**Outsourced (integrate, don't rebuild):**

| OSS | Mode | Replaces / extends |
|---|---|---|
| CCXT (incl. `ccxt.pro`) | Single `CcxtGateway` for REST + WS; also Hyperliquid | Scattered ccxt calls in `market_data.py`, `market_snapshot_service.py`, `live_small/launcher.py`, `manipulation/live_adapters.py`; stub `bybit.py`/`bitget.py`. `okx.py` posSide logic stays. Fills empty `providers/categories/dex/` |
| TradingAgents | Sidecar (heavy LangGraph deps) via existing `tradingagents_adapter.py` | Debate/verdict part of `research/multi_agent_orchestrator.py` |
| ai-hedge-fund | Pattern only | LLM emits rating + confidence + thesis only; `position_sizer.py` + firewall decide size |
| daily_stock_analysis | Product pattern | Watchlist → daily decision card; reuse `DailyOrderDigestScheduler` + `notification_dispatcher` |
| Vibe-Trading | Loop pattern | `strategy_copilot_orchestrator.py`: draft → backtest → gate → `failure_clustering` → `dsl_patch`, ≤ N rounds |
| Kronos | Job on `routers/inference.py` queue, same interface as `forecast_adapters.py` (TimesFM/Chronos) | Forecast bands feed sizing/risk alerts and an iOS card; never a direct entry signal |
| OpenBB | Separate process over HTTP (**AGPL-3.0**); its MCP server backs data tools | Data-type tools in `research/tool_registry.py`; self-maintained news/macro scrapers |
| Nautilus / Qlib / vn.py | On demand only | Nautilus only when a strategy Freqtrade cannot run appears (tick/order-book level, cross-asset margin). Qlib worker for equity factor research. vn.py gateway for CTP |

Hard rule: **no LLM output may carry quantity or notional into the order path.**

## 2. Frozen (kept working, no new features, not deleted)

- Tenant SaaS surface: billing, subscriptions, invites, quota warnings, tenant runtime provisioning (`BILLING_ENABLED=false`, `TENANT_RUNTIME_PROVISIONING_ENABLED=false` stay default).
- RLS/tenant plumbing stays as-is (removing it is riskier than keeping it); a single bootstrap tenant is the only supported configuration.
- `sidecar/nautilus/` (until its trigger condition is met).
- Notification channels beyond the 1–2 actually used.
- `multi_agent_orchestrator.py` debate flow — deleted once the TradingAgents sidecar is stable.

## 3. Roadmap

| # | Priority | Item | Acceptance |
|---|---|---|---|
| 1 | P0 | Overfitting gate in `backtest_robustness_service.py`: rolling walk-forward, trade-bootstrap Monte Carlo, Deflated Sharpe Ratio, PBO (CSCV); hard gate in `strategy_promotion_service` for **all** strategy sources | Report over all `strategy_presets.py`; at least one clearly overfit preset is blocked |
| 2 | P0 | Opinion/size decoupling + TradingAgents sidecar | Unit test: any quantity/notional in LLM output is ignored |
| 3 | P1 | `CcxtGateway` + Hyperliquid | Testnet open → reconcile → close, visible in ledger, covered by emergency stop |
| 4 | P1 | Daily decision card (Web + iOS home + one push channel) | 7 consecutive days unattended |
| 5 | P1 | Vibe iteration loop | One idea → gated DSL in ≤ 5 rounds, or an explicit failure reason |
| 6 | P2 | Kronos service | Bands shown on iOS; used in sizing |
| 7 | P2 | OpenBB service + `tool_registry` split into MCP tools | Data tools served by OpenBB MCP |
| 8 | — | Nautilus / Qlib / vn.py | Only on trigger |

Also: rename `factor_qlib.py` (it does not import qlib; it is LightGBM/Ridge).

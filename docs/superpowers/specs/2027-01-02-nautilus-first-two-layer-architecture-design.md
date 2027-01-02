# Nautilus-First Two-Layer Personal Quant Architecture

> Status: Accepted · Date: 2027-01-02
> Supersedes: the **execution-engine choice (Freqtrade primary / Nautilus frozen)** in `2027-01-02-personal-first-oss-integration-design.md`
> Keeps: personal-first (SaaS frozen), 5-pillar Overfitting Gate (`2027-01-02-overfitting-gate-design.md`), no-LLM-sizing hard rule, Web + iOS cockpit, risk firewall & emergency stop

## 0. Premise Change & First-Principles Verdict

Target scope is **personal (and future small-circle) cross-market compounding** across:
- **Crypto** (Binance, OKX, Bybit, Hyperliquid / dYdX — funding, vol, stat-arb, momentum)
- **Prediction Markets** (**Polymarket CLOB** — LLM/Agent event probability vs. implied odds)
- **US Equities & FX** (**Interactive Brokers IBKR** — equities, FX IDEALPRO, futures/options)
- **Capital curve**: small capital (high-Sharpe niches like Polymarket mispricing & crypto funding/vol) → large capital (L2 order book execution, slippage/impact control, cross-asset low-correlation portfolio).

Under this premise, **NautilusTrader** is the only open-source engine that fits end-to-end:
- **Freqtrade** → **Frozen (maintenance only)**: crypto-only (CCXT), no FX/equities/Polymarket, Python polling architecture cannot scale to L2/slippage execution. Keep running existing strategies; zero new R&D.
- **AlphaLoop Native OMS** → **Lightweight manual / paper / emergency fallback only**: do not build a multi-market institutional OMS from scratch.
- **NautilusTrader** → **Sole ultimate backtest & live execution engine**: Rust core + Python strategy layer, official adapters for Binance/OKX/Bybit/dYdX/Hyperliquid + Interactive Brokers (US stocks/FX/options/futures) + **Polymarket CLOB** (`nautilus_trader.adapters.polymarket`), identical event-driven code from tick/L2 backtest to paper to live.

## 1. Two-Layer Architecture

### Layer 1: Execution & High-Fidelity Backtest Engine (`sidecar/nautilus/` + `nautilus_strategies/`)
- **First-class Python strategies**: Deprecate DSL-to-Nautilus transpilation (`compile_dsl_to_nautilus_strategy()` in `execution_drivers.py` only emits toy RSI/EMA code and drops multi-asset/L2 semantics). All new strategies are standard `nautilus_trader.trading.strategy.Strategy` Python classes versioned in Git under `nautilus_strategies/` and content-hashed (`sha256(strategy_code + config)`).
- **Unified Parity**: One strategy class runs on `BacktestNode` (Parquet `ParquetDataCatalog`, L2/quote/bar + realistic fee/slippage/impact) → paper/sandbox → live `TradingNode`.
- **Real Sidecar Runtime**: Upgrade `sidecar/nautilus/server.py` (currently a 203-line `py_compile` stub that never launches `TradingNode` or streams fills) into a real process supervisor managing:
  - `POST /v1/backtests` (`BacktestNode` + parameter sweep + slippage/liquidity stress)
  - `POST /v1/deployments` (isolated `TradingNode` subprocess per deployment, real adapter config)
  - `POST /v1/deployments/{id}/{pause|resume|stop}`
  - `POST /v1/emergency/stop` (cancel all open orders, optional reduce-only flatten, halt entries — wired directly into AlphaLoop's `EmergencyStopService`)
  - Real `OrderFilled` / position / equity / heartbeat callbacks to `POST /api/v2/execution/sidecar/fills` (HMAC-SHA256 signed).
- **Operational Dependencies**:
  - Pin exact `nautilus_trader==<tested_version>` in `sidecar/nautilus/requirements.txt` (do not float `>=`).
  - Polymarket Polygon signing keys & CLOB creds live strictly inside the Nautilus sidecar container env/secrets, never in main DB plaintext.
  - IBKR connectivity runs via a companion IB Gateway (IBC) container on an optional compose profile.

### Layer 2: Alpha Brain, Gate, Risk & Cockpit (`backend/` + `web/` + `macos-app/AlphaLoopIOS/`)
- **Alpha Production**:
  - **Polymarket Event Alpha**: Multi-agent debate (TradingAgents sidecar + news/research MCP/OpenBB) outputs calibrated event probability $p_{est}$ + confidence + thesis → deterministic edge & fractional-Kelly sizer compares against Polymarket CLOB implied probability $p_{mkt}$ (net of spread/fees) → submits bounded orders via Nautilus Polymarket adapter. **Hard rule stays: LLM never outputs order quantity or notional.**
  - **Crypto / FX / US Equities Alpha**: Quantitative factors, stat-arb, funding/basis, and time-series volatility/path models (Kronos via `routers/inference.py` + `forecast_adapters.py` for regime/sizing/risk alerts).
- **Ruthless Overfitting & Capacity Gate** (P0 #1 — **DONE** for DSL, extend bridge for Nautilus):
  - Reuse our 5-pillar gate (`rolling_walk_forward`, `monte_carlo`, `deflated_sharpe`, `pbo_cscv`, `param_plateau`) + add **slippage/fee/liquidity-impact stress** (`1x / 2x / 3x` cost & book depth cap).
  - Persist `OverfittingGateEvaluation` keyed by `sha256(strategy_code + config)` (reusing `dsl_hash` column as artifact hash); block live Nautilus deployment unless passed on real historical data.
- **Independent Hard Risk & Cross-Asset Capital Allocation**:
  - Volatility-targeted / correlation-aware capital allocation across strategies (strict per-trade max drawdown at small capital; risk-parity / vol targeting at large capital).
  - Global `AccountRiskFirewall` (fail-closed on new entries, always allows reduce-only closes) + `EmergencyStopService` reaching both Freqtrade (legacy) and Nautilus sidecar + Web/iOS cockpit & daily decision card.

## 2. Frozen / Maintenance-Only

- **SaaS plumbing**: billing, subscriptions, invites, quota warnings, tenant provisioning (keep working, add nothing; single personal tenant only).
- **Freqtrade**: keep running legacy strategies; migrate proven strategies to Nautilus one by one; zero new R&D.
- **DSL-to-Nautilus compiler**: frozen/deprecated in favor of native Nautilus `Strategy` Python classes.
- **Native OMS**: manual click-to-trade / lightweight paper / fallback only.

## 3. Updated Execution Roadmap

| # | Priority | Milestone | Status / Acceptance |
|---|---|---|---|
| 1 | P0 | 5-Pillar Overfitting Gate + hard promotion/live-deploy enforcement | **DONE** (`2027-01-02-overfitting-gate-design.md`, 2,429 tests green) |
| 2 | P0 | **Nautilus Sidecar v2 Runtime** (`TradingNode` + `BacktestNode` + Parquet catalog + real fill/equity streaming + `EmergencyStopService` kill hook + pinned `nautilus_trader` version + Overfitting Gate + slippage/capacity bridge for Python strategies) | Live testnet order (Binance/OKX or Polymarket sandbox) → real fill streamed into AlphaLoop ledger → emergency stop cancels & halts |
| 3 | P0 | **LLM Probability/Opinion ↔ Deterministic Sizing Decoupling + TradingAgents Sidecar** | Unit test proves any qty/notional in LLM output is stripped; Polymarket edge/Kelly sizer computes exact bounded size |
| 4 | P1 | **First Money-Making Vertical: Polymarket Event-Edge Pipeline** (Agent probability estimator → edge filter → Nautilus `POLYMARKET` adapter paper/small-live) | End-to-end paper/small-live execution on Polymarket CLOB with full ledger reconciliation & risk firewall |
| 5 | P1 | **Daily Decision Card (Web + iOS + 1 push channel)** | Watchlist + Polymarket mispricings + open risk/PnL pushed 7 consecutive days unattended |
| 6 | P2 | **IBKR Gateway + Crypto/FX/Equity Multi-Asset Nautilus Strategies + Kronos Vol/Path Adapter** | At least 1 crypto + 1 IBKR (FX/equity) Nautilus strategy pass the 5-pillar + cost-stress gate |
| 7 | P2 | **OpenBB Data Microservice (AGPL-isolated) + MCP Tool Split** | Data tools served via OpenBB MCP; legacy fragile scrapers retired |
| 8 | — | **Qlib / vn.py** | Optional offline workers on demand only |

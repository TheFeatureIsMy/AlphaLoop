# Nautilus Sidecar v2 Runtime & LLM Opinion/Sizing Decoupling Design (P0 #2 + P0 #3)

> Status: Accepted · Date: 2027-01-02
> Parent architecture: `2027-01-02-nautilus-first-two-layer-architecture-design.md`

## 1. Scope

Delivers the two foundational P0 milestones of the Nautilus-first two-layer architecture:
1. **P0 #2 — Nautilus Sidecar v2 Runtime & Native Python Strategy Path**
   - Upgrade `sidecar/nautilus/` from a `py_compile` stub into a supervised runtime daemon managing isolated `TradingNode` / `BacktestNode` subprocesses, real HMAC-signed fill/heartbeat streaming, and a fail-closed emergency-stop kill switch.
   - Establish `nautilus_strategies/` as the first-class native Python `Strategy` registry (deprecating the toy RSI/EMA DSL transpiler), with deterministic artifact hashing `sha256(source + canonical_config)`.
   - Extend the 5-pillar Overfitting Gate (`backtest_robustness_service.py`) with a **Cost & Liquidity Capacity Stress** check (`1x / 2x / 3x` fee+slippage multipliers + book-depth cap) and a Nautilus `BacktestNode` result bridge (`evaluate_nautilus_backtest_gate`).
   - Wire `POST /api/v2/emergency/stop` into the Nautilus sidecar so a single kill command stops Freqtrade, engages `AccountRiskFirewall`, pauses active deployments, and halts Nautilus with cancel-all.
2. **P0 #3 — Strict LLM Opinion/Probability ↔ Deterministic Sizing Decoupling**
   - Enforce the hard architectural invariant: **no LLM output may carry quantity, notional, stake, or leverage into the order path.**
   - Sanitize all LLM/TradingAgents payloads into pure `ResearchOpinion` (directional rating + confidence + `risk_veto`) or `EventProbabilityOpinion` (calibrated event probability $p_{est}$ + confidence + `risk_veto`).
   - Compute exact bounded order sizes deterministically via:
     - Directional R-multiple + volatility-targeted sizer (`size_from_research_opinion`) for Crypto / US Equities / FX.
     - Fractional-Kelly + net-edge + CLOB book-depth capacity sizer (`size_polymarket_event_opinion`) for Polymarket binary event markets.
   - Support TradingAgents as an isolated HTTP sidecar (`TRADINGAGENTS_SIDECAR_URL`) with sanitized normalization.

## 2. Nautilus Sidecar v2 Protocol

All `/v1/*` endpoints require HMAC-SHA256 headers (`X-AlphaLoop-Timestamp`, `X-AlphaLoop-Signature`, `X-AlphaLoop-Tenant-Id`) within a 300s replay window (fail-closed when `NAUTILUS_SIDECAR_SECRET` is unset).

| Endpoint | Purpose |
|---|---|
| `GET /health` | Unauthenticated liveness probe (`ok`, `nautilus_version`, `halted`, `running_nodes`) |
| `GET /v1/health` | Signed health + supported venues (`BINANCE`, `OKX`, `BYBIT`, `DYDX`, `HYPERLIQUID`, `POLYMARKET`, `INTERACTIVE_BROKERS`) + active deployment list |
| `GET /v1/deployments` | List supervised deployment records (PID, status, last heartbeat, fills pushed, artifact hash) |
| `POST /v1/deployments` | Rejects HTTP 423 when `halted=True`; writes & AST/syntax-validates native Python strategy; launches supervised `node_runner.py` subprocess (or dry/validation mode when configured) |
| `POST /v1/deployments/{id}/{pause\|resume\|stop}` | Sends clean lifecycle control (SIGTERM → wait → SIGKILL on stop/pause; relaunch on resume if not halted) |
| `POST /v1/backtests` | Runs `BacktestNode` (including optional `cost_multipliers=[1.0, 2.0, 3.0]`) and returns normalized `equity_curve`, `trades`, `metrics`, `variant_returns`, and `cost_stress` for AlphaLoop's Overfitting Gate |
| `POST /v1/emergency/stop` | Writes local kill-switch sentinel file, sets `halted=True`, terminates/cancels all running nodes, returns stopped IDs |
| `POST /v1/emergency/resume` | Removes kill-switch sentinel file and clears `halted=False` (does not auto-restart stopped strategies) |

### Telemetry & Kill-Switch Defense-in-Depth
- `node_runner.py` emits single-line JSON telemetry prefixed with `ALPHALOOP_EVENT:` (`fill`, `heartbeat`, `error`). `runtime_manager.py` tails stdout asynchronously and forwards `fill` events to `POST /api/v2/execution/sidecar/fills` with HMAC signature.
- Every native strategy inheriting `AlphaLoopNautilusStrategy` polls the local kill-switch sentinel file (`NAUTILUS_KILL_SWITCH_FILE`) on every bar/quote/timer tick: if present, it immediately cancels all open orders and refuses new entries while still permitting reduce-only exits.

## 3. Native Strategy Artifact Hashing & Cost-Capacity Stress Gate

- Artifact hash: `compute_nautilus_artifact_hash(strategy_code, config) = sha256(normalized_code + canonical_json(config))`.
- Stored in `OverfittingGateEvaluation.dsl_hash` so existing hash-bound clearance checks (`OverfittingGateRepository`, `StrategyPromotionService`, `POST /api/v2/execution/deployments`) work identically for both legacy DSL and native Python strategies.
- Cost & Liquidity Capacity Stress (`compute_cost_capacity_stress`):
  - Evaluates strategy net return & Sharpe at `1x`, `2x`, and `3x` baseline fee+slippage.
  - Gate requires: `2x` stress net return `> 0` and `2x` stress Sharpe `>= 0.20`, and if `order_notional_usd` & `top_book_depth_usd` are provided, `order_notional_usd / top_book_depth_usd <= max_depth_utilization` (default `0.20`).

## 4. LLM Opinion ↔ Deterministic Sizing Boundary

### Forbidden Keys (Stripped Recursively)
`qty`, `quantity`, `size`, `position_size`, `notional`, `notional_usd`, `amount`, `stake`, `stake_amount`, `usd`, `dollar_amount`, `leverage`, `contracts`, `shares`, `order_value`, `allocation_usd`, `order_qty`, `target_qty`, `max_qty`.

### Directional Sizing (`size_from_research_opinion`)
1. `sanitize_llm_opinion(raw)` strips all forbidden keys and validates `rating` (`Buy`, `Overweight`, `Hold`, `Underweight`, `Sell`), `confidence` $\in [0, 1]$, and `risk_veto`.
2. If `risk_veto` is true, `rating == "Hold"`, or `AccountRiskFirewall` blocks entries → `recommended_qty = 0`.
3. Effective risk budget: `base_risk_pct * |conviction(rating)| * confidence * vol_scalar` where `vol_scalar = clamp(target_annual_vol / realized_annual_vol, 0.25, 1.5)` (when `realized_annual_vol` is provided).
4. Delegates to `compute_position_size(...)` for exact R-multiple math, market lot rounding, and liquidation safety check.

### Polymarket Fractional-Kelly Edge Sizing (`size_polymarket_event_opinion`)
1. `sanitize_event_probability_opinion(raw)` strips all forbidden keys and validates `estimated_prob` $p \in (0.01, 0.99)$, `confidence` $c \in [0, 1]$, and `risk_veto`.
2. Evaluates both YES (buy at `yes_ask`) and NO (buy at `no_ask = 1 - yes_bid`, true prob `1 - p`) sides net of CLOB fee (`fee_bps`):
   - Effective entry price $q_{eff} = \min(0.999, q \cdot (1 + \text{fee\_bps}/10000))$
   - Net edge $\text{edge} = p_{side} - q_{eff}$
3. Rejects (size = 0) if `risk_veto`, firewall blocked, or $\text{edge} < \text{min\_edge\_bps} / 10000$ (default 300 bps = 3%).
4. Full binary Kelly fraction: $f^* = \frac{p_{side} - q_{eff}}{1 - q_{eff}}$.
5. Bounded allocation fraction: $f_{alloc} = \min\!\left(\text{kelly\_fraction} \cdot c \cdot f^*,\; \text{max\_event\_exposure\_pct}/100\right)$.
6. Capacity cap: `notional = min(account_equity * f_alloc, available_depth_usd * max_book_depth_share)` (default 20% of top-of-book depth).
7. Binary shares: `shares = floor((notional / q_eff) * 100) / 100`.

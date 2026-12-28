---
title: Exchange-Native Bracket Orders & Pluggable NautilusTrader Sidecar Execution Engine
date: 2026-12-28
status: approved
---

# Exchange-Native Bracket Orders & Pluggable NautilusTrader Sidecar Design

## 1. Motivation & Problem Statement

AlphaLoop V3 unified multi-asset execution via `LiveDSLStrategyRunner` and `BrokerExecutionService`. While effective for multi-market paper validation and low-frequency strategies, two production execution gaps must be closed for real capital:

1. **Server-Side Stop-Loss / Take-Profit Protection**: Polling-based exit evaluation leaves positions unprotected during network outages, worker restarts, or sudden flash wicks. Entries on OKX, Alpaca, and supported brokers must attach **exchange-native bracket / OCO / attached-algo stop-loss and take-profit orders** atomically at order submission time.
2. **Battle-Tested Live Execution Engine Parity**: A lightweight custom Python polling runner cannot match mature event-driven execution engines (such as **NautilusTrader**) on deterministic OMS order-state machines, WebSocket disconnect recovery, partial-fill reconciliation, exchange microstructure edge cases, and backtest-to-live parity.

Rather than rewriting AlphaLoop's AI research, Strategy Studio, Risk Firewall, and Journal Control Plane, AlphaLoop adopts a **Control Plane + Pluggable `ExecutionEngineDriver` Architecture**.

## 2. Part 1 — Exchange-Native Bracket / Attached SL/TP Orders

### 2.1 Unified Contract

`BrokerExecutionService.place_order(...)` and `POST /api/v2/brokers/orders` accept:
- `stop_loss: float | None = None`
- `take_profit: float | None = None`

Every broker adapter validates price direction (for `buy`: `stop_loss < ref_price < take_profit`; for `sell`: `take_profit < ref_price < stop_loss`) and returns explicit bracket metadata:
- `bracket_mode`: `"exchange_native"` | `"broker_bridge"` | `"control_plane_managed"` | `"none"`
- `bracket_attached`: `bool`
- `stop_loss`: `float | None`
- `take_profit`: `float | None`

### 2.2 Venue-Specific Implementations

| Venue | Mechanism | Details |
| :--- | :--- | :--- |
| **OKX v5** | `attachAlgoOrds` on `POST /api/v5/trade/order` | Quantizes `slTriggerPx` and `tpTriggerPx` to instrument `tickSz`; sets `slOrdPx="-1"` / `tpOrdPx="-1"` (market execution on trigger) and `slTriggerPxType="last"` / `tpTriggerPxType="last"`. Ignored when `reduce_only=True`. |
| **Alpaca v2** | `order_class="bracket"` (both SL+TP) or `"oto"` (single leg) on `POST /v2/orders` | Attaches `stop_loss={"stop_price": ...}` and/or `take_profit={"limit_price": ...}` atomically; enforces `day`/`gtc` TIF compatibility. |
| **Futu / LongPort / QMT** | Native bridge pass-through + explicit `bracket_mode` | Forwards `stop_loss` / `take_profit` to REST bridge payloads where supported; reports `"control_plane_managed"` when the active SDK path does not support atomic bracket attachment (never silent drop). |
| **Paper** | `PaperSignalPosition` SL/TP ledger | Existing mark-to-market SL/TP enforcement. |

`LiveDSLStrategyRunner._execute_order` forwards computed `stop_loss` and `take_profit` on all automated live/demo entries.

## 3. Part 2 — Pluggable `ExecutionEngineDriver` & NautilusTrader Sidecar

### 3.1 Driver Boundary (`backend/app/services/execution_drivers.py`)

```
AlphaLoop Control Plane (AI Research · DSL Studio · Risk Firewall · Journal)
                           │
                ExecutionDriverRegistry
             ┌─────────────┴─────────────┐
             ▼                           ▼
     NativeOMSDriver          NautilusSidecarDriver
   (LiveDSLStrategyRunner)   (Per-Tenant TradingNode Container)
   Paper · Low-Freq · Multi  Crypto (OKX/Binance/Bybit) & IBKR Live
```

### 3.2 Data Model Extension

`StrategyDeployment` gains two backwards-compatible columns (Alembic migration `e1a7c4f2b9d0`):
- `engine_driver: String(32)` — default `"native_oms"`, accepts `"native_oms"` | `"nautilus_sidecar"`.
- `sidecar_metadata: JSON` — stores sidecar health, endpoint reference, compiled strategy class name, remote deployment status, and last fill/heartbeat timestamp.

### 3.3 DSL-to-NautilusTrader Strategy Compiler

`compile_dsl_to_nautilus_strategy(name, dsl, deployment)` compiles AlphaLoop Strategy Rule DSL into a standalone Python module subclassing `nautilus_trader.trading.strategy.Strategy` and `StrategyConfig`, including:
- Indicator window warm-up & bar subscription (`subscribe_bars`),
- Entry/Exit DSL rule translation (`rsi`, `ema`, `sma`, `macd`, `atr`, `bbands`, cross/threshold operators),
- Native `self.order_factory.bracket(...)` / `market(...)` order construction with hard `stop_loss_pct` and `take_profit_pct`,
- `on_order_filled` callback emitting signed fill telemetry back to AlphaLoop Control Plane (`POST /api/v2/execution/sidecar/fills`).

### 3.4 Per-Tenant Isolation & Security for Sidecars

- **Container-per-tenant isolation**: `docker-compose.nautilus.yml` + `sidecar/nautilus/` runs one isolated non-root container per tenant with `no-new-privileges:true`, CPU/RAM caps, and tenant-scoped `TENANT_ID`.
- **HMAC-SHA256 control-plane auth**: Both control commands (`AlphaLoop -> Sidecar`) and fill callbacks (`Sidecar -> AlphaLoop`) are signed with `X-AlphaLoop-Timestamp` + `X-AlphaLoop-Signature` (replay window 300s) using `NAUTILUS_SIDECAR_SECRET`.
- **Fail-closed transparency**: When `NAUTILUS_SIDECAR_URL` is unconfigured or unreachable, `NautilusSidecarDriver` never fakes fills or silently falls back to `native_oms`; it surfaces `sidecar_offline` status and offers a one-click downloadable **Nautilus Strategy & Docker Bundle** (`GET /api/v2/execution/deployments/{id}/nautilus-bundle`).

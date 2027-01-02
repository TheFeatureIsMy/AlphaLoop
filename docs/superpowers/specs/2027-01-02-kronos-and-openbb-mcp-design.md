# Kronos Time-Series Forecast & OpenBB AGPL-Isolated MCP Design (P2 #6 + P2 #7)

> Status: Accepted · Date: 2027-01-02
> Parent roadmap: `2027-01-02-nautilus-first-two-layer-architecture-design.md` (Items #6 and #7, P2)

## 1. P2 #6 — Kronos Financial Time-Series Forecast (`forecast_adapters.py` + `routers/inference.py`)

### Role Boundary
Kronos (MIT license, OHLCV-native foundation model) outputs **probabilistic price path bands (`p10 / p50 / p90`) and predicted horizon volatility** — strictly for:
1. Volatility-regime risk scaling (`suggested_vol_risk_scalar` $\in [0.25, 1.25]$) and stress alerts.
2. Web / iOS visual forecast band card.

**Hard invariant:** Kronos bands are never treated as a standalone direct buy/sell entry trigger.

### Integration Contract
- `KronosAdapter` in `app/services/forecast_adapters.py` shares the unified `async forecast(history, horizon)` contract with `TimesFMAdapter` and `ChronosAdapter`, plus `async forecast_ohlcv(candles, horizon)` for full OHLCV inputs.
- Execution backends (in priority order, strictly fail-honest):
  1. Isolated HTTP inference service (`KRONOS_SERVICE_URL`, optional `KRONOS_SERVICE_TOKEN`).
  2. Local `kronos` Python runtime when installed.
  3. Cloud Run compute offload when enabled.
  4. Otherwise returns `status="unavailable"` (never fabricated synthetic bands).
- `POST /api/inference/kronos-forecast` records every request in `InferenceJob` (`queued -> running -> completed | failed`) via `InferenceQueueService`.

## 2. P2 #7 — OpenBB AGPL-Isolated Data Microservice & MCP Tool Split

### License Isolation (AGPL-3.0)
AlphaLoop's main `backend/` MUST NEVER `import openbb`. All interaction with OpenBB goes over HTTP (`OPENBB_API_URL`) to a separate container (`docker-compose.openbb.yml`).

### Standardized Data Endpoints (`openbb_client.py`)
- `get_fundamentals(symbol)` — financial ratios & earnings metrics.
- `get_macro_calendar(start_date, end_date)` — macro economic events (FOMC, CPI, NFP).
- `get_options_iv(symbol)` — implied volatility & put/call skew summary.
- `get_news(symbol, limit)` — multi-source financial news (retiring fragile custom scrapers).

### Two-Plane MCP Tool Catalog (`mcp_tool_catalog.py`)
Splits agent tools cleanly into:
- **`data_plane`** (read-only market/fundamentals/macro/options/news): backed by OpenBB MCP when `OPENBB_API_URL` / `OPENBB_MCP_URL` is configured, with built-in fallback.
- **`control_plane`** (AlphaLoop-owned proprietary execution, risk firewall, 6-pillar overfitting gate, deterministic Kelly/R-multiple sizer, Nautilus deployments, emergency stop): ALWAYS served exclusively by AlphaLoop.

# AlphaLoop Cloud Run Compute Offload Architecture Design

**Date:** 2026-12-29
**Status:** Proposed (ready for implementation after P0 infra hardening)
**Scope:** Stateless burst-compute offload on Google Cloud Run (`asia-southeast1`) alongside the Aliyun Kuala Lumpur ECS control plane (`api.novspaceai.xyz`).

---

## 1. Problem & Goals

The Aliyun ECS production stack (`docker-compose.cloud.yml`) runs PostgreSQL 16 (512 MB), Redis (200 MB), FastAPI API (768 MB), Worker (512 MB), Freqtrade (640 MB), and Cloudflared (128 MB) on a memory-constrained single host. To keep the control-plane image lean and prevent OOMs, production builds disable heavy AI/ML extras (`INSTALL_AI_DEPS=false`, `INSTALL_TRADINGAGENTS=false`, `INSTALL_HEAVY_ML=false`).

**Goals:**
1. Unlock heavy ML / factor / robustness / multi-agent research workloads (`lightgbm`, `torch`, `timesfm`, `chronos-forecasting`, `langgraph`, `tradingagents`) without upsizing the ECS host or risking OOM on live trading/API containers.
2. Keep **zero database access** from Cloud Run — PostgreSQL RLS, credentials, and execution state remain strictly inside the ECS private network.
3. Preserve **graceful degradation**: when `COMPUTE_CLOUDRUN_URL` is unset or unreachable, the ECS backend automatically falls back to lightweight local computation (zero breaking change for dev/CI/offline installs).
4. Stay inside Google Cloud Run's Always Free tier for normal personal/small-team usage (`min-instances=0`, `max-instances=2`, Singapore `asia-southeast1` ~10 ms RTT to Kuala Lumpur ECS).

**Non-Goals (explicitly kept on ECS):**
- PostgreSQL 16, Redis, Freqtrade / Nautilus live execution, and real-time WebSocket / ticker / price-alert loops must stay on ECS (stateful, 24/7 persistent connections, static egress IP for exchange whitelists).

---

## 2. Target Topology

```text
Web (Cloudflare Pages) / iOS
        │ HTTPS / WSS
        ▼
Cloudflare Tunnel ──▶ Aliyun Kuala Lumpur ECS (Core Control Plane)
                        ├── api (768m) ──▶ Redis Pub/Sub ◀──▶ WS clients
                        ├── worker (512m) — real-time loops + CommandBus
                        ├── postgres (512m, RLS) + R2/OSS encrypted backups
                        ├── redis (200m)
                        └── freqtrade (640m, static egress IP)
                                │
                                │ HTTPS POST + X-Compute-Signature / Bearer
                                │ (~10ms RTT, asia-southeast1)
                                ▼
             Google Cloud Run: alphaloop-compute (asia-southeast1)
               • Stateless FastAPI container (2–4 GiB RAM, 2 vCPU)
               • min-instances=0 (scale to zero = $0 idle), max-instances=2
               • Timeout: 300s, Concurrency: 1–2 per instance
               • Includes libgomp1, lightgbm, torch/timesfm, langgraph
               • Zero DB credentials, zero exchange API keys
```

---

## 3. Service Boundary & Contracts (`services/compute-cloudrun/`)

### 3.1 Proposed Repository Layout

```text
services/
└── compute-cloudrun/
    ├── Dockerfile          # python:3.11-slim + libgomp1 + requirements-compute.txt; listens on ${PORT:-8080}
    ├── requirements.txt    # fastapi, uvicorn, numpy, pandas, scipy, lightgbm, (optional torch/timesfm/langgraph)
    ├── app/
    │   ├── main.py         # /health, /v1/* endpoints, Bearer auth middleware
    │   ├── auth.py         # constant-time HMAC / Bearer token verification
    │   ├── schemas.py      # strict Pydantic v2 I/O schemas with row/size caps
    │   └── runners/
    │       ├── robustness.py   # Walk-Forward / Monte Carlo / Parameter Grid stress tests
    │       ├── factors.py      # Alpha158 / LightGBM IC & factor evaluation
    │       └── forecast.py     # TimesFM / Chronos zero-shot time-series forecast
    └── tests/
        └── test_compute_api.py
```

### 3.2 HTTP API Contract

Every `/v1/*` request requires `Authorization: Bearer <COMPUTE_CLOUDRUN_SECRET>` and `X-Request-Id: <uuid>`.

| Endpoint | Replaces / Accelerates on ECS | Input Payload (JSON) | Output Payload (JSON) |
|---|---|---|---|
| `GET /health` | Readiness & warm-up probe | — | `{"status":"ok","engines":{"lightgbm":true,"timesfm":false}}` |
| `POST /v1/robustness` | `app/services/backtest_robustness_service.py` | Trades/equity series, DSL params, `n_simulations` (cap 2000), `splits` | Walk-forward folds, Monte Carlo percentiles (`p5/p50/p95`), max drawdown distribution, `compute_ms` |
| `POST /v1/factors/evaluate` | `app/services/factor_qlib.py` / `factor_research.py` | OHLCV bars (capped at 50k rows), factor specs, horizon | IC / RankIC / IR, quantile returns, LightGBM feature importances, `compute_ms` |
| `POST /v1/forecast` | `app/services/forecast_adapters.py` | Price/return series, `horizon`, `model` (`timesfm`/`chronos`/`arima`) | Point forecast + confidence intervals (`p10/p50/p90`), `model_used`, `compute_ms` |

**Phase 2 (optional):**
- `POST /v1/ai/research-graph`: offloads heavy LangGraph / TradingAgents multi-agent research runs (receives tenant-scoped LLM endpoint/key strictly in-memory for the single request over TLS, never logged or persisted).

### 3.3 ECS Sidecar Client (`backend/app/services/compute_client.py`)

Mirrors the existing `nautilus_sidecar_url` / `nautilus_sidecar_secret` pattern in `backend/app/config.py`:

```python
compute_cloudrun_url: str = ""
compute_cloudrun_secret: str = ""
compute_cloudrun_timeout_s: float = 120.0
```

Execution flow inside ECS `worker` (for async CommandBus jobs) or `api` (for short interactive requests):
1. Check if `settings.compute_cloudrun_url` is configured.
2. Send bounded JSON payload over HTTPS with `Authorization: Bearer <secret>` and retry once on transient `502/503` (Cloud Run cold-start / scale-up).
3. Validate response schema on ECS, persist results into PostgreSQL under the tenant's RLS context, and emit completion event via `ws_manager.broadcast(...)` (delivered across containers via the P0 Redis Pub/Sub bridge).
4. If Cloud Run is unconfigured, times out, or returns `5xx`, log structured warning and **fall back** to the existing local lightweight implementation.

---

## 4. Security & Cost Guardrails

1. **Authentication (defense-in-depth)**:
   - Preferred: Cloud Run deployed with `--no-allow-unauthenticated` + GCP Service Account ID token (`Authorization: Bearer <oidc-id-token>`) **or** public ingress protected by a 256-bit `COMPUTE_CLOUDRUN_SECRET` verified with `hmac.compare_digest` (simpler initial setup, zero GCP IAM key rotation needed on ECS).
2. **Input Bounds**:
   - Reject payloads > 5 MB (`Content-Length` guard) and cap simulation counts / bar lengths to prevent memory exhaustion or slowloris billing spikes.
3. **Zero Persistence & Secret Hygiene**:
   - No DB URLs, no `ALPHALOOP_ENCRYPTION_KEY`, no exchange credentials stored in Cloud Run environment variables.
   - Request bodies are never logged.
4. **Hard Cost Controls**:
   - `--region asia-southeast1` (Singapore — low latency to Kuala Lumpur ECS, avoids Binance US geo-blocks if market fetches are ever added).
   - `--min-instances 0 --max-instances 2 --memory 2Gi --cpu 2 --timeout 300 --concurrency 2`.
   - GCP Billing Budget Alert at `$1.00/month`.

---

## 5. Deployment & Antigravity Integration

- **One-click prototyping / updates via Antigravity**: `services/compute-cloudrun/` is self-contained (single `Dockerfile` listening on `${PORT:-8080}`), so Antigravity's Cloud Run integration can deploy/update it directly without touching ECS or triggering `deploy-backend.yml`.
- **Production CI (optional later)**: add `.github/workflows/deploy-compute-cloudrun.yml` scoped strictly to `paths: ["services/compute-cloudrun/**"]` using Workload Identity Federation (keyless GCP auth).

---

## 6. Phased Implementation Plan

1. **Phase 1 (MVP — 1 PR)**:
   - Scaffold `services/compute-cloudrun/` with `/health` + `/v1/robustness` + `/v1/factors/evaluate` (LightGBM enabled cleanly on Linux x86_64).
   - Add `compute_cloudrun_url` / `compute_cloudrun_secret` / `compute_cloudrun_timeout_s` to `backend/app/config.py` and `ComputeCloudRunClient` with local fallback.
   - Wire into `backtest_robustness_service.py` and `factor_research.py`.
2. **Phase 2 (ML Forecasting — 1 PR)**:
   - Add `Dockerfile.ml` variant (or lazy model download from GCS cache) for `TimesFM` / `Chronos` on `/v1/forecast` (4 GiB memory tier).
3. **Phase 3 (Standalone Previews via Antigravity Starter Tier)**:
   - Package `docs/user-guide/` as a static Nginx Cloud Run preview site for public documentation sharing.

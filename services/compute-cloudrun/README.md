# AlphaLoop Cloud Run Burst-Compute Service (`alphaloop-compute`)

Stateless, scale-to-zero Python compute microservice designed to offload heavy
CPU/RAM workloads (Qlib Alpha158 + LightGBM cross-sectional ranking, Walk-Forward
/ 2D parameter grid robustness + Monte Carlo bootstrap) from the Aliyun ECS
control plane (`api.novspaceai.xyz`) onto Google Cloud Run (`asia-southeast1`,
~10 ms RTT to Kuala Lumpur).

- **Zero database access** (no PostgreSQL credentials or exchange API keys).
- **Authenticated** via constant-time Bearer token (`COMPUTE_CLOUDRUN_SECRET`).
- **Always Free friendly**: `min-instances=0`, `max-instances=2`, `2Gi` RAM.

## Local Run & Test

```bash
cd services/compute-cloudrun
pip install -r requirements.txt pytest
COMPUTE_CLOUDRUN_SECRET=dev-secret uvicorn app.main:app --port 8080
pytest tests/ -q
```

## Deploy to Google Cloud Run (`asia-southeast1`)

```bash
SECRET=$(openssl rand -hex 32)
gcloud run deploy alphaloop-compute \
  --source services/compute-cloudrun \
  --region asia-southeast1 \
  --memory 2Gi \
  --cpu 2 \
  --timeout 300 \
  --concurrency 2 \
  --min-instances 0 \
  --max-instances 2 \
  --allow-unauthenticated \
  --set-env-vars "COMPUTE_CLOUDRUN_SECRET=${SECRET}"
```

Or deploy directly via **Antigravity one-click Cloud Run deployment** targeting
`services/compute-cloudrun/` and setting `COMPUTE_CLOUDRUN_SECRET`.

## Connect from Aliyun ECS (`/opt/alphaloop/.env`)

```env
COMPUTE_CLOUDRUN_URL=https://alphaloop-compute-<hash>-as.a.run.app
COMPUTE_CLOUDRUN_SECRET=<same-secret-as-above>
COMPUTE_CLOUDRUN_TIMEOUT_S=120
```

When `COMPUTE_CLOUDRUN_URL` is unset or temporarily unavailable, AlphaLoop's ECS
backend automatically falls back to lightweight local computation.

## Endpoints

- `GET /health` — Readiness & active engine flags (`lightgbm`, `timesfm`, `chronos`).
- `POST /v1/factors/qlib-rank` — Qlib Alpha158 + LightGBM/Ridge cross-sectional ranking.
- `POST /v1/robustness` — IS/OOS Walk-Forward + 2D Stop-Loss/Take-Profit Grid + Monte Carlo bootstrap.
- `POST /v1/forecast` — Time-series forecasting (uses TimesFM/Chronos on `Dockerfile.ml`, or damped Holt + empirical bootstrap on the lean 2 GiB image).

## Standalone Bilingual User Guide Preview

`docs/user-guide/` includes its own `Dockerfile` ready for Antigravity Starter Tier or Cloud Run:

```bash
gcloud run deploy alphaloop-docs \
  --source docs/user-guide \
  --region asia-southeast1 \
  --allow-unauthenticated
```

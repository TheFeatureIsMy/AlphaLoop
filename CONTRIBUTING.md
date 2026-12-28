# Contributing & Team Collaboration Guide

Welcome to **AlphaLoop (`phosphor-terminal`)**! This guide explains how collaborators develop, preview, test, and submit Pull Requests safely without risking production data or secrets.

## 1. Branch & Review Model

- **`main` is protected**: Never push directly to `main`. Every change enters through a Pull Request.
- **Branch naming**: `feat/<short-topic>`, `fix/<short-topic>`, or `docs/<short-topic>` (e.g. `feat/strategy-heatmap-export`).
- **Merge gate**:
  1. All CI checks pass (`Backend`, `Backend on PostgreSQL`, `Tenant isolation`, `Web typecheck`, `Web E2E`, `Security Scan`).
  2. At least 1 approval from the repository maintainer (`CODEOWNER`).
  3. Once merged into `main`, GitHub Actions automatically rolls out Web (Cloudflare Pages) and Backend (Aliyun ECS + Alembic migrations).

## 2. Two Development & Preview Tracks

### Track A — Fast Frontend / UX Iteration (Zero Local Backend Needed)

Ideal for UI polish, new charts, workbench improvements, or copy/layout changes:

```bash
git checkout -b feat/my-ui-idea
cd web && npm ci
VITE_API_TARGET=https://api.novspaceai.xyz npm run dev
```

- Open `http://localhost:5173` and log in with **your own invited isolated tenant account** (your data, strategies, and API keys are 100% isolated by PostgreSQL RLS).
- When ready, push your branch and open a Pull Request against `main`:
  - `.github/workflows/deploy-web.yml` **automatically deploys an isolated Cloudflare Pages preview URL** (`https://<branch>.alphaloop-web.pages.dev`) and comments the clickable preview link right on your PR.
  - CORS for `*.alphaloop-web.pages.dev` is pre-authorized on `api.novspaceai.xyz`, so both you and the maintainer can click the preview link and verify live before merging!

### Track B — Full-Stack / Backend / Database Changes (Isolated Local Sandbox)

Required whenever modifying `backend/` APIs, services, workers, or database schemas:

```bash
git checkout -b feat/my-backend-feature
cp .env.example .env
docker compose up -d   # Isolated local PostgreSQL + Redis + API (:8000) + Web (:3000)
```

Run backend verification before opening your PR:

```bash
cd backend
python3 -m pytest tests/ -q --timeout=300
alembic heads          # Must show a single head if you added a migration
```

- **Never connect your local dev backend to the production PostgreSQL database.**
- Every new tenant-owned table MUST include an Alembic migration with PostgreSQL RLS (`ENABLE ROW LEVEL SECURITY`) and `GRANT` statements for `alphaloop_app` and `alphaloop_worker`.

## 3. Product Ideas & Bug Reports

- Open a **GitHub Issue** for feature ideas, UX proposals, or bugs.
- Superadmins can copy sanitized bug context directly from **Settings → 平台用户与异常观测** (`Copy排错`) and paste it into an Issue for immediate triage.

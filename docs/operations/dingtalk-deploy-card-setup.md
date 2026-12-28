# DingTalk Single-Card Live Deployment Progress Setup

AlphaLoop's CI/CD workflows (`.github/workflows/deploy-backend.yml` and `.github/workflows/deploy-web.yml`) use `scripts/notify-dingtalk-card.py` to avoid multi-message deployment spam in DingTalk groups.

This stays completely inside GitHub Actions and does **not** alter tenant notification settings (`notification/dingtalk` remains a zero-friction personal webhook).

## Automatic Modes

1. **Interactive Card Live Progress Mode** (when all 4 Enterprise App secrets below are set):
   - Creates **one** Interactive Card (`POST /v1.0/card/instances/createAndDeliver`) when the workflow starts.
   - Updates that **same** card in place (`PUT /v1.0/card/instances`) at each stage (`15% → 45%/50% → 75% → 100%`) using `outTrackId = deploy-<target>-<github.run_id>`.
   - Independent of the production backend, so progress updates continue working even while ECS containers are restarting.
2. **Anti-Spam ActionCard Fallback Mode** (when only `DINGTALK_DEPLOY_WEBHOOK` is set):
   - Skips intermediate `start` / `update` pushes so the group is never spammed.
   - Sends **one** final clickable `actionCard` when the release finishes (success or failure).

## Enabling Live In-Place Progress Cards (5 Minutes, Free)

### 1. Create an Enterprise Internal App Robot
1. Open [DingTalk Open Platform](https://open-dev.dingtalk.com) → **Enterprise Internal Apps** → Create app (e.g. `AlphaLoop`).
2. Record **Client ID** (`AppKey`) and **Client Secret** (`AppSecret`).
3. Add the **Robot** capability, choose **Stream Mode** (future-proof for bidirectional ChatOps), and publish a version internally (instant, no external review).
4. In **Permissions**, enable:
   - `Card.Instance.Write` (create and update interactive card instances)
   - `qyapi_robot_sendmsg` (send messages as enterprise robot)
5. Add the `AlphaLoop` robot into your release DingTalk group.

### 2. Create 1 Deployment Progress Card Template
In **Card Platform** (`卡片平台`) → **Create Template** (`消息卡片` → `自定义模板`), bind these string variables (matching `scripts/notify-dingtalk-card.py`):

| Variable Key | Recommended Component | Example Value |
|---|---|---|
| `title` | Card Header Title | `🔄 AlphaLoop 后端发布（吉隆坡 ECS）` |
| `status_badge` | Header Tag / Subtitle | `🔄 部署中` / `🟢 已生效` / `🔴 发布异常` |
| `progress_bar` | Bold Text / Markdown | `▓▓▓▓▓▓▓▓▓░░░░░ 75%` |
| `commit_sha` | Metadata Field | `28b2383a1b2c` |
| `commit_msg` | Metadata Field | `feat(feedback): add in-app feedback` |
| `steps_md` | Markdown Block | Numbered step list with `✅` / `🔄` / `⏳` / `❌` |
| `updated_at` | Footer Subtext | `12-28 12:40:12` |
| `app_url` | Button 1 Open URL | `https://app.novspaceai.xyz` |
| `run_url` | Button 2 Open URL | `https://github.com/.../actions/runs/...` |

Publish the template and copy its **`cardTemplateId`** (e.g. `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx.schema`).

### 3. Add GitHub Repository Secrets
In GitHub Repository → **Settings → Secrets and variables → Actions**, add:

- `DINGTALK_APP_CLIENT_ID`
- `DINGTALK_APP_CLIENT_SECRET`
- `DINGTALK_DEPLOY_OPEN_CONVERSATION_ID` (the group's `openConversationId`, starts with `cid...`)
- `DINGTALK_DEPLOY_CARD_TEMPLATE_ID`
- *(Optional)* `DINGTALK_APP_ROBOT_CODE` (defaults to `DINGTALK_APP_CLIENT_ID`)

Keep `DINGTALK_DEPLOY_WEBHOOK` / `DINGTALK_DEPLOY_SECRET` as fallback if desired.

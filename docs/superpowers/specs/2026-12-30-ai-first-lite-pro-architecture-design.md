---
title: AI-First Lite/Pro Dual-Mode Cockpit, Floating Q-Bot Copilot & Control MCP Architecture
date: 2026-12-30
status: approved
supersedes:
  - docs/superpowers/specs/2026-12-27-alphaloop-v3-unified-architecture-design.md
---

# AI-First Lite/Pro Dual-Mode Cockpit, Floating Q-Bot Copilot & Control MCP Architecture

## 1. Motivation & Product Direction

AlphaLoop has accumulated deep quantitative infrastructure across strategy Rule DSL, multi-asset backtesting/robustness, managed strategy deployments (`StrategyDeployment`), unified paper & direct broker execution, four-tier risk protection (`AccountRiskFirewall`, `RiskRulesService`, `EmergencyStopService`), manipulation radar, V5 dual-track AI research, Qlib Alpha158 factors, and RAG knowledge vault.

However, presenting all 8+ specialist workbenches and a heavy left sidebar at once creates unnecessary cognitive overhead for everyday trading and makes the product feel like an admin console rather than a modern AI-native trading terminal.

This specification introduces three cohesive upgrades:

1. **OKX-Style `Lite ⇄ Pro` Mode Switch (`appMode: "lite" | "pro"`)**:
   - **Lite (Default — Top Glass Nav, Zero Left Sidebar)**:
     - Eliminates the left sidebar completely in Lite mode in favor of a sleek **Top Glass Navigation Bar** (`LiteTopNav.tsx`) containing the `ALPHALOOP` brand mark, 3 inline pill tabs (**收益与持仓** `/`, **策略工坊** `/factory`, **风控中心** `/risk`), live `模拟盘/实盘` toggle, Risk Guard status pill, OKX-style `Lite ⇄ Pro` segmented switch, and Settings shortcut (`/settings`).
     - **`/` Clean Full-Bleed Quant Cockpit (`AILiteCockpitPage.tsx`)**: Opens directly to full-width **Quantitative PnL Hero + Live Equity Curve + Running Strategies (1-click Pause/Resume/Scan/Manual Tune) + 3-Tab Live Trading Details (Current Positions / Open Orders / Trade Fills)** — zero inline AI prompt box cluttering the canvas.
   - **Pro (Full Quant Mode)**:
     - One-click expansion revealing the full Pro sidebar & all advanced workbenches (`/desk`, `/radar`, `/research`, `/trade`, `/ai-engine`, `/knowledge`, `/settings`) with zero data duplication.

2. **Global Floating 2D Q-Version Mascot & Claude/Korus-Style AI Dialog (`FloatingMascotCopilot.tsx`)**:
   - Mounted globally across both Lite and Pro pages in `App.tsx`.
   - Bottom-right **Q-Version 2D Mascot Orb** (pearl-white rounded head, volt-lime `#D8FF3D` ear pods, cursor-tracking blinking eyes, unread pending-approval badge) toggles a floating AI dialog modeled after **Claude App / Korus App**:
     - Header showing active Agent engine (`Antigravity CLI (agy)` / `Claude CLI` / `Qoder CLI` / `Built-in Native`) and mounted MCP tools + Ops Skills count;
     - Collapsible **`推理思考` (Thinking)** reasoning trace block;
     - Structured **MCP Tool Chain** timeline (`✓ mcp.tool_name() 34ms`, `⏳ pending L3`);
     - Inline **Action Diff Approval Cards** (`修改前 → 修改后` + `[拒绝]` / `[✓ 确认执行]` + `[手动调整]`);
     - Bottom composer with inline **Engine selector** (`auto` / `antigravity` / `claude-code` / `qoder` / `native`) and **Permission Mode selector** (`approve_all` 全部审批 / `balanced` 平衡托管 / `full_auto` 完全放权).

3. **Agent CLI + Control Plane MCP + Operational Skills Architecture**:
   - Rather than hardcoding bespoke LLM prompts, AlphaLoop exposes its full Control Plane as **MCP Tools** over `GET /api/mcp/tools` and `POST /api/mcp/rpc` (`tools/list`, `tools/call`) alongside 3 operational **`SKILL.md`** playbooks (`alphaloop-strategy-ops`, `alphaloop-risk-ops`, `alphaloop-live-triage`).
   - Supported Agent CLI runtimes (`antigravity` via `agy`, `claude-code`, `qoder`) connect to these Control MCP tools and Skills when installed; when an external CLI/SDK is unavailable (or `native` is chosen), `CopilotControlService` falls back cleanly to the built-in native planner while emitting the exact same `thinking` + `tool_chain` + `pending_actions` contract.
   - **Unified Safety Gate**: Every mutating Control MCP tool (`alphaloop_create_strategy_draft`, `alphaloop_update_deployment_params`, `alphaloop_toggle_deployment`, `alphaloop_update_risk_rules`, `alphaloop_toggle_block_new_entries`, `alphaloop_trigger_emergency_stop`) routes strictly through `CopilotControlService`'s 3-tier permission matrix (`approve_all` / `balanced` / `full_auto`) so external Agent CLIs can never bypass L3 confirmation cards or `TenantAuditLog` recording.

## 2. Backend Architecture

### 2.1 Copilot Endpoints (`backend/app/routers/copilot.py`)
- `GET /api/copilot/state`: Returns tenant-scoped live snapshot (active deployments, paper PnL, risk firewall summary, pending confirmation actions, live `engines` availability from `agent_runtime.factory.runtime_status()`, `mcp_tools_count`, and loaded `ops_skills`).
- `POST /api/copilot/chat`: Accepts `{ message, permission_mode, account_mode, engine, active_route, history }` and returns `{ reply, permission_mode, engine_used, thinking, tool_chain, skills_used, actions_executed, pending_actions, invalidated_queries }`.
- `POST /api/copilot/actions/{action_id}/confirm` & `/reject`: Tenant-scoped confirmation/cancellation with 15-min TTL and `TenantAuditLog` recording.

### 2.2 Control Plane MCP Tools (`backend/app/services/copilot_mcp_tools.py` + `routers/mcp.py`)
| MCP Tool | Risk Tier | Backing Service / Model |
| :--- | :---: | :--- |
| `alphaloop_get_portfolio_state` | L1 | `PaperBrokerService`, `StrategyDeployment`, `AccountRiskFirewall`, `RiskRulesService` |
| `alphaloop_list_deployments` | L1 | `StrategyDeployment` |
| `alphaloop_get_risk_rules` | L1 | `RiskRulesService`, `AccountRiskFirewall` |
| `alphaloop_scan_manipulation_radar` | L1 | `build_live_radar_service` |
| `alphaloop_create_strategy_draft` | L2 | `StrategyRepository`, `StrategyV2`, `StrategyVersion`, `StrategyDeployment` |
| `alphaloop_update_deployment_params` | L2 / L3 (live) | `StrategyDeployment` |
| `alphaloop_toggle_deployment` | L2 (paper) / L3 (live) | `StrategyDeployment.status` (respects `LIVE_SMALL_ENABLED`) |
| `alphaloop_update_risk_rules` | L3 | `RiskPolicy` / `RiskPolicyVersion` |
| `alphaloop_toggle_block_new_entries` | L3 | `AccountRiskFirewall` |
| `alphaloop_trigger_emergency_stop` | L3 | `StrategyDeployment` + `AccountRiskFirewall` |

### 2.3 Operational Skills (`backend/app/services/research/specs/skills/`)
- `alphaloop-strategy-ops/SKILL.md`: Rule DSL v2.5 drafting, SL/TP & risk sizing guardrails, and Paper-first deployment workflow.
- `alphaloop-risk-ops/SKILL.md`: Risk firewall threshold tuning, manual block new entries, and emergency stop escalation protocol.
- `alphaloop-live-triage/SKILL.md`: Live drawdown diagnosis, open position/order review, and manipulation radar cross-checking.

### 2.4 Per-Tenant Headless Antigravity CLI (`agy`) Auth (`backend/app/services/antigravity_auth_service.py`)
- **Headless OAuth 2.0 + PKCE**: Uses `agy login --no-browser` so remote headless servers require zero local browser or SSH tunnel. Users click `GET /login/start`, open the Google OAuth URL in their own browser, and paste the authorization code / callback URL back into `POST /login/submit`.
- **Per-Tenant Filesystem Isolation**: Every tenant receives a dedicated `0700` directory (`ALPHALOOP_CLI_HOME_ROOT/tenant_<id>`) injected via `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, and `XDG_CACHE_HOME`.
- **Encrypted PostgreSQL Persistence**: On successful login, credential files inside the tenant's isolated HOME are packaged and encrypted with AlphaLoop's per-tenant HKDF Fernet key (`ProviderSecretCodec`) into `provider_configs` (`category="agent_cli"`, `provider_name="antigravity"`), automatically hydrated after container restarts, and wiped on `POST /logout`.
- **Session Safety**: Max 1 active login subprocess per tenant, 5-minute TTL auto-reaping, and strict `(tenant_id, user_id)` ownership checks.

## 3. Frontend Architecture (`web/src/`)
- **`web/src/lib/appMode.tsx`**: Persists `appMode` (`lite` | `pro`), `permissionMode` (`approve_all` | `balanced` | `full_auto`), and `copilotEngine` (`auto` | `antigravity` | `claude-code` | `qoder` | `native`).
- **`web/src/components/shell/LiteTopNav.tsx`**: Top Glass Navigation Bar rendered in `lite` mode (zero left sidebar).
- **`web/src/features/cockpit/AILiteCockpitPage.tsx`**: Full-bleed Quant Cockpit (PnL Hero + Equity Curve + Running Strategies + 3-Tab Positions/Open Orders/Fills).
- **`web/src/features/cockpit/FloatingMascotCopilot.tsx`**: Global floating 2D Q-Bot orb + Claude/Korus-style AI dialog with collapsible Thinking trace, MCP Tool Chain timeline, inline Diff Approval Cards, and Engine/Permission selectors.
- **`web/src/App.tsx`**: Conditionally renders `<LiteTopNav />` (Lite) vs `<AppSidebar />` (Pro), and mounts `<FloatingMascotCopilot />` globally inside `ShellFrame`.

## 4. Verification Plan
- Backend: `ALLOWED_HOSTS='["*"]' ./.venv/bin/python -m pytest tests/test_copilot_control.py tests/test_v3_platform.py -q` covering L1/L2/L3 permission matrix, Control MCP JSON-RPC `tools/list` & `tools/call` permission gating, `thinking`/`tool_chain`/`engines`/`ops_skills` responses, and tenant isolation.
- Frontend: `cd web && npx tsc -b && npm run test:unit && npm run build`.

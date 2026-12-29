---
title: AlphaLoop Native iOS Companion App Redesign (V3 Mobile-First)
date: 2026-12-29
status: proposed
supersedes:
  - docs/superpowers/specs/2026-11-15-web-ios-first-architecture-design.md (Section 3 iOS MVP Scope)
---

# AlphaLoop Native iOS Companion App Redesign (V3 Mobile-First)

## 1. Problem Statement & Product Positioning

The current `AlphaLoopIOS` app (`macos-app/AlphaLoopIOS/`) mirrors the legacy desktop/Web navigation verbatim across five flat tabs (`Overview / Strategies / Execution / Risk / Settings`) and includes desktop-centric artifacts that fail on a 6-inch screen:

1. **Web-Shrunk Information Architecture**: High-value V3 mobile workflows (AI Research Briefs, Signal Approval, Real-Time Alerts) are buried inside a secondary card on the Dashboard, while low-frequency admin and authoring tools (412-line tenant billing/member/audit CRUD in Settings, read-only DAG Canvas, 90-day backtest polling) occupy prime navigation slots.
2. **Broken Account-Mode Parity**: `IOSDashboardView` hardcodes a `"模拟 PAPER"` badge and ignores AlphaLoop V3's unified 3-mode account domain (`paper` / `broker_demo` / `live`).
3. **Missing Safety & Distribution Basics**: No connection to the real Emergency Stop endpoint (`POST /api/v2/emergency/stop`), deployment target locked at `iOS 26.0`, release fallback pointing to `https://api.example.com`, server URL edits requiring a cold restart, and zero real-time WebSocket/push/widget/offline capabilities.

### Core Positioning: "Command & Pulse Companion"

AlphaLoop Web is the **Alpha Creation Workbench** (research, DSL authoring, visual canvas, multi-parameter backtesting, tenant administration).
AlphaLoop iOS is the **Away-from-Desk Command & Pulse Companion** designed around three strict mobile principles:

- **10-Second Situational Awareness**: Know total equity, intraday P&L, active risk pressure, and strategy health in one glance.
- **30-Second Decision & Approval**: Consume distilled AI/scanner intelligence and act (paper-track, bracket order with R-sizer, or dismiss) with one thumb.
- **3-Second Fail-Safe Intervention**: Close positions, pause bots, lock new entries, or trigger global Emergency Stop with Face ID protection and zero accidental taps.

---

## 2. Web vs. iOS Capability Matrix

| Capability | Web Workbench | Native iOS App | Rationale |
| :--- | :--- | :--- | :--- |
| **Account Equity & Positions (Paper / Demo / Live)** | Full multi-panel desk | **Core (Pulse + Trade)** | Highest-frequency away-from-desk check |
| **AI V5 Research Reports & Scanner Signals** | Full graph, prompt & factor lab | **Distilled Executive Card + 1-Tap Action** | Read thesis & approve/track on commute |
| **Price / RSI / Drawdown Alerts** | Full rule table | **Core (Push + Quick Create/Toggle)** | Mobile is the primary alert surface |
| **Quick Order + R-Multiple Position Sizer** | 2/3 + 1/3 OMS terminal | **Native Bottom Sheet (Market/Limit + R-Sizer)** | Fast tactical execution with guardrails |
| **Managed Strategy Deployments (`StrategyDeployment`)** | Create, edit DSL, deploy | **Monitor + Pause / Resume / Stop only** | Operational control without editing code |
| **Risk Firewall & Global Emergency Stop** | Risk center + header stop | **Core (Dedicated Shield + Biometric Gate)** | Mission-critical mobile kill-switch |
| **Post-Trade Journal & PnL Calendar** | Full correlation matrix & attribution | **Compact Daily/Weekly Heatmap + Quick Tags** | Evening review & mistake tagging |
| **Visual DAG Canvas / Strategy DSL Editor** | Primary authoring tool | **Removed** (deep-link "Open on Web") | Unusable on phone screens |
| **90-Day Backtest & Robustness Grid** | Full Cloud Run compute UI | **Removed** (view finished summary only) | Desktop research workflow |
| **Tenant Billing, Member CRUD, Audit Logs, Provider Keys** | Admin Settings | **Removed** (read-only Tenant badge only) | Security & low-frequency desktop admin |

---

## 3. Core User Journeys

1. **Morning / Commute Pulse (Target: < 10s)**:
   Open app (or glance at Home Screen Widget) -> Verify active Account Mode (`PAPER` / `DEMO` / `LIVE`) -> Scan Hero Equity, Intraday P&L, Active Risk Pressure, and Running Bots -> Swipe down or tap into a moving position.
2. **Signal & AI Brief Triage (Target: < 30s)**:
   Tap Push Notification (`alphaloop://signal/{id}`) -> Land directly on Signal/AI Brief Detail Sheet -> Review Rating, Conviction, Bull/Bear Thesis, Suggested Entry/SL/TP -> Tap **`+ Paper Track`** or **`Quick Order (1% R)`** (pre-filled R-Multiple ticket) or swipe to archive.
3. **Intraday Tactical Adjustment (Target: < 15s)**:
   Switch to **Trade** -> Tap open position -> Inspect live mark price vs. SL/TP range bar -> Market Close (Face ID required in `LIVE` mode) or cancel pending limit order.
4. **Emergency Drawdown / Market Crash (Target: < 5s)**:
   Tap Red Risk Banner on Pulse (or switch to **Shield**) -> Tap **Block New Entries** (persists across restarts) or drag **Slide to Emergency Stop** -> Authenticate with Face ID -> Haptic confirmation + immutable status banner.

---

## 4. Information Architecture (4 Bottom Tabs + Profile Sheet)

Replacing the legacy 5-tab Web clone with **4 high-frequency bottom tabs** and moving low-frequency preferences into a **Profile/Settings Sheet** accessible from the top-left avatar on Pulse:

```text
AlphaLoop iOS Root (Authenticated)
├── Top Context Capsule (Pulse & Trade): [Account Mode Picker: PAPER | DEMO | LIVE] + [Connection Pulse]
│
├── Tab 1: Pulse (态势) — SF Symbol: waveform.path.ecg
│   ├── Degraded / Risk Alert Banner (only shown when warning/critical)
│   ├── Hero Equity Card (Mode-aware: Equity, Day P&L, Margin/Cash, 7D Mini Sparkline)
│   ├── Active Positions Preview (top 3 movers + SL/TP progress bar -> tap to Trade)
│   ├── Running Bots Strip (active StrategyDeployments heartbeat pills)
│   └── Pending Signals & Alerts Callout (unread count -> jump to Signals)
│
├── Tab 2: Signals (情报) — SF Symbol: sparkles (with unread badge)
│   ├── Segmented Control: [Action Queue] | [AI Briefs] | [Alerts]
│   ├── Action Queue: High-conviction signals with swipe actions (+Paper / Quick Order / Dismiss)
│   ├── AI Briefs: V5 multi-agent verdict cards -> tap opens Executive Report Sheet
│   └── Alerts: Active price/RSI/drawdown rules + "+" Quick Alert Creator Sheet
│
├── Tab 3: Trade (交易) — SF Symbol: arrow.left.arrow.right
│   ├── Compact Mode Asset Ribbon (Equity / Available / Unrealized P&L)
│   ├── Segmented Control: [Positions] | [Orders] | [Bots]
│   ├── Positions: Open positions with entry/mark/SL/TP bar + tap for Close/Detail Sheet
│   ├── Orders: Pending limit orders with 1-tap Cancel
│   ├── Bots: Managed StrategyDeployments with Pause / Resume / Stop (+ "Edit on Web")
│   └── Toolbar "+" Action: Quick Order Bottom Sheet (Market/Limit + inline R-Multiple Sizer)
│
├── Tab 4: Shield (风控) — SF Symbol: shield.lefthalf.filled
│   ├── Firewall Status & Safety Command Deck
│   │   ├── Persistent "Block New Entries" Toggle (Face ID)
│   │   └── "Slide to Emergency Stop" (POST /api/v2/emergency/stop + Face ID + Haptic)
│   ├── Risk Guard Utilization Bars (Daily Loss, Max Drawdown, Exposure, Concentration)
│   └── Compact Trading Journal (Month PnL Calendar Heatmap + Recent Settled Trades + Quick Mistake/Setup Tagging)
│
└── Modal Sheet: Profile & Settings (top-left button on Pulse)
    ├── Tenant & Role Summary (read-only)
    ├── Server Environment (Prod `api.novspaceai.xyz` / Staging / Custom — hot-swaps without restart)
    ├── Security (Face ID on App Launch, Face ID for Live Execution)
    ├── Notifications (APNs permission, alert channel preferences)
    ├── Appearance & Language (zh-CN / en-US, Price Color Convention: Green-Up vs Red-Up)
    └── Sign Out
```

---

## 5. Native iOS Visual & Interaction System

Retains AlphaLoop's **Obsidian & Tungsten Amber** brand identity while adopting native iOS spatial rhythm and OLED legibility:

### 5.1 Color & Mode Signifiers
- **Surfaces**: OLED Canvas `#07090D`, Elevated Card `#0F1218`, Sheet/Group `#141821`, Hairline Border `white @ 8%`.
- **Semantic Accents**: Tungsten Amber `#E5A93C` (primary brand/action), Bull `#14C878`, Bear `#EF455A`, Warning `#F59E0B`, Info `#60A5FA`.
- **Unmistakable Account Mode Visual Coding** (prevents accidental Live trades):
  - `PAPER`: Tungsten Amber `#E5A93C` pill & subtle top-edge tint.
  - `BROKER_DEMO`: Sky Blue `#60A5FA` pill.
  - `LIVE`: Emerald `#14C878` pulsing live dot + explicit `LIVE` badge on every order confirmation button + mandatory Face ID.

### 5.2 Typography & Layout Rules
- **Numeric Precision**: Every price, equity figure, P&L, and percentage MUST use `.monospacedDigit()` so live WebSocket ticks never cause horizontal layout jitter.
- **Typography Hierarchy**: Native SF Pro Display/Text for readable Chinese/English prose & AI briefs (replacing overuse of tiny 10pt monospace everywhere); SF Mono reserved strictly for ticker symbols, prices, timestamps, and metrics.
- **Touch & Gesture Ergonomics**: Minimum `44×44pt` hit targets; destructive actions (`Close All`, `Emergency Stop`) require either a slide-to-confirm control or confirmation sheet + biometric verification; semantic haptics via `.sensoryFeedback(...)`.
- **Progressive Disclosure**: Replace wall-of-cards scrolling with native `.sheet` detents (`.medium`, `.large`) for Quick Order, AI Report Reader, Position Detail, and Alert Creation.

---

## 6. iOS-Exclusive Native Capabilities

1. **Real-Time WebSocket + Offline Read Cache**:
   - Connect `WebSocketManager` via short-lived WS ticket on foreground; gracefully disconnect on background.
   - Persist last-known Pulse snapshot (equity, positions, risk state) into an App Group container (`group.com.alphaloop.ios`) so cold launch renders immediately with a subtle `"Updated 2m ago"` indicator if offline.
2. **APNs Push Notifications & Deep Linking**:
   - Register device token via new lightweight endpoint `POST /api/v2/notifications/devices/apns` (tenant-scoped, linked to `DeviceSession`).
   - Support universal/custom deep links: `alphaloop://signal/{id}`, `alphaloop://alert/{id}`, `alphaloop://research/{id}`, `alphaloop://shield`.
3. **WidgetKit (Home Screen & Lock Screen)**:
   - Reads cached App Group snapshot + periodic timeline refresh (15-min cadence).
   - **Small Widget**: Account Mode badge, Total Equity, Intraday P&L %.
   - **Medium Widget**: Equity + Top 2 Open Positions + Risk Firewall status dot.
   - **Lock Screen Accessory**: Compact Day P&L & Risk indicator.
4. **ActivityKit / Dynamic Island (Phase 3)**:
   - Opt-in Live Activity when a high-conviction Live strategy is running or a critical drawdown warning is active.
5. **Biometric Security (`LocalAuthentication`)**:
   - Mandatory Face ID / Touch ID (with passcode fallback) for: Live order submission, Market Close All, Block/Unblock New Entries, and Global Emergency Stop.

---

## 7. Technical Architecture & API Mapping

### 7.1 Target & Configuration Fixes
- **Minimum iOS Deployment Target**: Lower from `iOS 26.0` to **`iOS 17.0`** in `macos-app/project.yml` (enables `@Observable`, `sensoryFeedback`, WidgetKit interactive intents, ActivityKit, and covers virtually all modern iPhones).
- **Production Endpoint & Hot-Swap**:
  - Release default `APIBaseURL`: `https://api.novspaceai.xyz` (Debug Simulator stays `http://127.0.0.1:8000`).
  - Wrap `LiveNetworkClient` in an `@Observable` `AppEnvironment` container so changing server URL re-initializes the client immediately without restarting the app.
- **Shared Core Isolation**: Continue compiling shared `AlphaLoop/Models`, `Services`, `Localization`, `State` with zero unguarded `AppKit` imports; introduce `AlphaLoopIOS/Features/{Pulse,Signals,Trade,Shield,Settings}` cleanly separated from legacy macOS views.

### 7.2 Backend Endpoint Mapping

| iOS Module | Existing Backend Endpoints | New / Delta Required |
| :--- | :--- | :--- |
| **Auth & Session** | `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me`, `GET /auth/tenant` | None |
| **Pulse (Overview)** | `GET /api/overview`, `GET /api/v2/brokers/paper/account`, `GET /api/v2/execution/deployments`, `GET /api/v2/risk/overview` | Optional: unified `GET /api/v2/mobile/pulse` BFF to cut launch from 4 RTTs to 1 |
| **Signals & AI Briefs** | `GET /api/v2/signals`, `GET /api/ai-research/runs`, `GET /api/v2/alerts-v2`, `POST /api/v2/alerts-v2`, `PATCH /api/v2/alerts-v2/{id}` | None |
| **Trade & Quick Order** | `GET /api/v2/execution/orders-positions`, `POST /api/v2/brokers/position-size`, `POST /api/v2/brokers/orders`, `DELETE /api/v2/brokers/orders/paper/{id}`, `POST /api/v2/execution/deployments/{id}/{pause,resume,stop}` | None |
| **Shield & Emergency** | `GET /api/v2/risk/overview`, `GET /api/risk/rules`, `POST /api/risk/block-new-entries`, `POST /api/v2/emergency/stop` | None (already in `APIEmergency.swift`) |
| **Journal (Compact)** | `GET /api/v2/journal/equity-curve`, `GET /api/v2/journal/entries`, `POST /api/v2/journal/entries` | None |
| **Push (Phase 2)** | `backend/app/routers/notifications.py` | Add `POST/DELETE /api/v2/notifications/devices/apns` + APNs sender in `AlertEngineService` |

---

## 8. Phased Implementation Plan

### Phase 1 — Mobile-First Redesign & Functional Parity (Core MVP)
- Update `project.yml` to `iOS 17.0` and Release `APIBaseURL = https://api.novspaceai.xyz`; make `AppEnvironment` support hot-swapping server URL and global `AccountMode` (`paper` / `broker_demo` / `live`).
- Replace the 5-tab layout with the **4-Tab IA (`Pulse / Signals / Trade / Shield`) + Profile Sheet**.
- Remove desktop bloat (`IOSCanvasView`, 90-day backtest polling, tenant admin CRUD in Settings) and replace with "Open on Web" handoff links where relevant.
- Implement **Quick Order Sheet with inline R-Multiple Sizer**, **AI Brief Reader Sheet**, **Slide-to-Emergency-Stop** (`POST /api/v2/emergency/stop`), Face ID trading gates, and compact Journal PnL calendar.
- Update `AlphaLoopIOSUITests` to cover the new 4-tab flows cleanly and reliably.

### Phase 2 — Real-Time Sync, Offline Cache & TestFlight
- Wire `WebSocketManager` (ticket auth) for live position/equity updates on Pulse and Trade.
- Add App Group snapshot cache for instant offline-resilient launch.
- Add Apple Developer code-signing configuration and GitHub Actions TestFlight release workflow (manual dispatch / tag-triggered).

### Phase 3 — Native iOS Superpowers (Push, Widgets & Live Activities)
- Add backend APNs device registration + push dispatch from `AlertEngineService` and high-conviction signal triggers with deep links.
- Build `AlphaLoopWidgets` target (Small/Medium Home Screen + Lock Screen P&L widgets).
- Add Dynamic Island / Live Activity for active Live execution sessions and critical drawdown alerts.

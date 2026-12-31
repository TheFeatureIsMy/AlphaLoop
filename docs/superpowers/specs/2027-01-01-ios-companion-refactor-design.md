---
title: iOS Companion Refactor — v4.0 Four-Pillar Closure, Strict Channel Isolation & MVVM/HIG Consolidation
date: 2027-01-01
status: approved
supersedes:
  - docs/superpowers/specs/2026-12-29-ios-native-companion-redesign-design.md
---

# iOS Companion Refactor — v4.0 Four-Pillar Closure, Strict Channel Isolation & MVVM/HIG Consolidation

## 1. Scope, Supersession & Locked Decisions

This specification governs the `macos-app/AlphaLoopIOS` refactor and the minimal shared-layer
changes in `macos-app/AlphaLoop` required to support it. It supersedes
`docs/superpowers/specs/2026-12-29-ios-native-companion-redesign-design.md` **where that document
conflicts with the decisions below** (specifically: single-sheet ad-hoc state, `try?`-swallowed
loaders, ad-hoc segment integers, and unverified broker/Freqtrade read paths). The Obsidian Amber
visual identity and the safety-first risk principles from `2026-12-29` are retained.

User-confirmed decisions (2026-12-31):

1. **IA — Keep v4.0 Four Pillars and close the loops** (no separate retail `交易` tab):
   - Tab 1 `态势` (`pulse`), Tab 2 `策略实况` (`strategies`), Tab 3 `机会` (`opportunities`),
     Tab 4 `风控` (`shield`).
   - Position close/reduce, pending-order cancel, and SL/TP inspection live in Pulse position rows
     and pushed position/symbol detail screens — **never** a fifth bottom tab.
   - Alerts management (list, toggle, delete, create) is a segment of `机会` (Opportunities).
   - Order entry stays in the follow/execution sheet and signal/position detail flows.
2. **Visual direction — Obsidian Amber + native HIG matte**:
   - Keep `IOSTheme.accent = #E5A93C` on pure black `#000000` / matte card `#111318`. Do **not** switch
     to VOLT lime (Web's default `#D8FF3D` is intentionally not mirrored on iOS).
   - SF Pro / SF Mono, 1px hairlines, restrained integer font sizes, 3 spacing/radius scales, semantic
     components. Remove unused Liquid Glass modifiers and decorative glass nesting.
3. **Execution — Four logical batches (PR 1 → PR 4), delivered together in the working tree**:
   - Batch 1: This spec + `IOS.md` sync + `project.yml` source diet + high-risk bug stop-bleeding
     (`NetworkClient` auth/refresh/error parsing, `activeLocks` type mismatch, cross-mode bot leak).
   - Batch 2: Replace `IOSMobileAPI` with focused domain APIs + position close/reduce/cancel + Alerts CRUD.
   - Batch 3: Page ViewModels (`@MainActor @Observable`), unified `IOSRoute`/`IOSSheet` router,
     WebSocket real-channel subscriptions + debounced invalidation, single-flight loading & polling.
   - Batch 4: Design tokens & shared components, L10n persistence & iOS strings, price-color
     convention closure, unit tests (`AlphaLoopIOSTests`) & UI tests + preview mock server update.

## 2. Execution Channel Contract (`paper` vs `live`)

Backend verification established that `BrokerOrderRequest` has **no `account_mode` field**:
`broker_demo` and `live` order placement both hit `POST /api/v2/brokers/orders`, and demo-vs-real is
determined by the tenant's broker `ProviderConfig.config.mode`. Consequently:

- `IOSAccountMode` remains a **two-channel execution switch**: `.paper` and `.live`.
  - `.paper` = AlphaLoop **internal unified paper ledger**:
    - Account: `GET /api/v2/brokers/paper/account`
    - Positions: `GET /api/v2/signals/paper-positions?status=...&refresh=...&limit=100`
    - Positions carry `signal_id` and `status` (`open`, `pending`, `closed`, ...).
  - `.live` = **configured external broker channel** (OKX, Alpaca, Longport, Futu, QMT bridge):
    - Account/positions/orders: `GET /api/v2/brokers/overview` (login only — **no Freqtrade dedicated
      profile and no trader role required for GET**). Replaces `APIExecutionBFF.getOrdersPositions()`
      on Pulse, which hits `/api/execution/*` and returns **403 for normal tenants without a dedicated
      Freqtrade `TenantExecutionProfile`**.
    - Each broker account reports its own `mode` (`paper` / `live` / `demo` depending on provider);
      iOS surfaces that broker mode badge in live channel so users know whether the connected broker
      is in demo or real mode. iOS does not pretend `broker_demo` and `live` are separate broker APIs.
  - Journal reads pass `account_mode = env.accountMode.rawValue` (`paper` or `live`, both accepted by
    `/api/v2/journal/overview`).
  - Switching `accountMode` resets all four tab navigation stacks to root, cancels in-flight view-model
    loads, and triggers a fresh single-flight load. **No cross-mode fallback is allowed.**

## 3. Backend Endpoint & Permission Map (Verified Against Source)

Legend: `L` = authenticated (`get_current_user`), `T` = `require_trader_role` (owner/admin/member/trader,
not `viewer`; does **not** require platform superuser or Freqtrade dedicated), `FT` = dedicated
Freqtrade profile (`get_execution_client`). **iOS must not depend on any `FT` endpoint.**

| Domain | Method & Path | Perm | iOS Usage / Notes |
| :--- | :--- | :---: | :--- |
| Auth | `POST /auth/login` (form) | public | Form-urlencoded; Bearer attached if token exists |
| Auth | `POST /auth/refresh` `{refresh_token}` | public | Single-flight refresh via `TokenRefreshCoordinator` |
| Auth | `GET /auth/me`, `GET /auth/tenant` | L | Profile header; tenant 404 renders "未绑定租户", not network error |
| Auth | `POST /auth/ws-ticket` | L | Returns `{ticket}`; WS connects to `/ws?ticket=...` |
| Paper | `GET /api/v2/brokers/paper/account` | L | `IOSPaperAccountSummary` |
| Paper | `GET /api/v2/signals/paper-positions` | L | Bare envelope `{positions, total}`; `refresh=true` only on pull-to-refresh |
| Paper | `POST /api/v2/signals/{signal_id}/close-paper` | L | Path param is **`signalId`** (`pos.signalId`), body `{reason}`; closes `status == "open"` only (404 otherwise). Bypasses broker firewall — works even while manual block is active |
| Paper | `DELETE /api/v2/brokers/orders/paper/{order_id}` | T | Cancels **`pending`** paper limit order (422 if not pending). `order_id` accepts position `id` UUID. Returns `{status: "cancelled", ...}`; iOS checks 2xx |
| Brokers | `GET /api/v2/brokers/overview` | L | `{accounts, positions, orders, errors}`. Excludes internal `paper` ledger (`BROKER_MARKETS` only has `okx`, `alpaca`, `longport`, `futu`, `qmt_bridge`) |
| Brokers | `POST /api/v2/brokers/orders` | T | Body: `symbol`, `side` (`buy`/`sell`), `qty`, `order_type` (`market`/`limit`), `limit_price`, `stop_loss`, `take_profit`, `provider_name`, `leverage`, `margin_mode`, **`reduce_only`**, `time_in_force`. `provider_name == "paper"` routes to `PaperBrokerService.place_paper_order` (T) |
| Brokers | `DELETE /api/v2/brokers/orders/{provider}/{order_id}?symbol=...` | T | **`symbol` query is required by iOS caller** (OKX lookup stability); all query values percent-encoded via `URLComponents` |
| Brokers | `POST /api/v2/brokers/position-size` | L/T | R-multiple sizing (`IOSPositionSizeResult`) |
| Brokers | `GET /api/v2/brokers/status` | L | `market_capabilities` array |
| Signals | `GET /api/v2/signals?limit=` | L | Bare JSON array. List items do **not** include top-level `thesis` or `timeframe` (optional on DTO) |
| Signals | `GET /api/v2/signals/{uuid}` | L | Signal detail: `reasoning` (string or structured — decode flexibly), `trigger_condition`, `current_state`, `evidence`, `can_live_trade`, `risk_level`, `expires_at` |
| Signals | `POST /api/v2/signals/{id}/observe-paper` | L | Body `{size_usdt}` |
| Signals | `POST /api/v2/signals/{id}/archive` | L | Archive signal |
| Signals | `POST /api/v2/signals/{id}/push-order-ticket` | L | Returns `{sent, ticket}` (`IOSOrderTicketDispatchResponse`) |
| Signals | `POST /api/v2/signals/auto-discover` | L | Body `{market, open_paper, max_signals}` → `{created_count, paper_opened}` |
| Alerts | `GET /api/v2/alerts-v2` | L | `{alerts, total}` |
| Alerts | `POST /api/v2/alerts-v2` | T | `{symbol, condition_type, threshold, channels: ["inbox"], note, cooldown_minutes}` |
| Alerts | `PATCH /api/v2/alerts-v2/{id}` | T | `{enabled}` (also `threshold`, `note`, `channels`, `cooldown_minutes`) |
| Alerts | `DELETE /api/v2/alerts-v2/{id}` | T | Deletes rule |
| Alert types | `price_above`, `price_below`, `change_pct_above`, `change_pct_below`, `rsi_below`, `rsi_above`, `drawdown_above` | — | Exact 7 backend `condition_type` values |
| Bots | `GET /api/v2/execution/deployments` | L | `{deployments, total}` (`execution_mode`, `broker_provider`, ...) |
| Bots | `POST /api/v2/execution/deployments/{id}/{action}` | T | `action` ∈ `pause`, `resume`, `stop`, `run-now` **only**. Response has no top-level `status` — treat HTTP 2xx as success, never inspect `status == "ok"` |
| Runs | `GET /api/v2/strategy-runs?limit=` | L | Bare array `{id (UUID), mode, status, created_at}` |
| Runs | `GET /api/v2/strategy-runs/{uuid}/ledger?limit=` | L | Bare array of ledger events; only called with valid UUID run `id` |
| Research | `GET /api/ai-research/runs?limit=` | L | Bare array of runs |
| Research | `POST /api/ai-research/v2/runs` then `POST /api/ai-research/v2/runs/{id}/execute?async_mode=true` | L | Create run, then **await** async execute (202). Never fire an orphan `Task` calling synchronous `/execute` (which times out at 15s and swallows errors via `try?`) |
| News | `GET /api/v2/hotspots/ai-digest?limit=` | L | `digest` + `timeline`; bullet `id` uses `theme\|summary` (no 16-char prefix collisions) |
| Scanner | `GET /api/v2/scanner/snapshot` | L | Item 24h change key is **`change_24h_pct`** (not `change_pct_24h`), sector key `sector_name`, price key `price`, volume key `quote_volume_24h` |
| Scanner | `POST /api/v2/scanner/scan` | L | Returns `{hits: [...]}`; hit change key `change_24h_pct`, tags in `tags` |
| Radar | `GET /api/v2/manipulation/radar` | L | **Canonical path.** `/api/manipulation/radar` is **not registered** on backend (iOS previously hardcoded the 404 path) |
| Market | `GET /api/v2/trace/candles?symbol=...&timeframe=...&limit=` | L | Allowed `timeframe` only: `1m, 5m, 15m, 30m, 1h, 4h, 12h, 1d` (others 400). `symbol` must be percent-encoded (`BTC/USDT` → `BTC%2FUSDT`). 503 when market feed has no data |
| Risk | `GET /api/risk/overview` | L | `active_locks` items are `{lock, reason, tenant_id: Int?}` |
| Risk | `GET /api/risk/rules` | L | `RiskRulesResponse` |
| Risk | `POST /api/risk/block-new-entries`, `POST /api/risk/unblock` | T | Persistent manual block (survives restarts) |
| Risk | `POST /api/v2/emergency/stop` | T | Backend already persists manual block on emergency stop; iOS does **not** fire a redundant block call |
| Journal | `GET /api/v2/journal/overview?account_mode=` | L | `paper` / `live` / `broker_demo` / `all` supported by backend |
| Journal | `POST /api/v2/journal/entries` | T | Upsert setup tag, mistake tags, notes |

### 3.1 Known Backend Constraint on Broker `reduce_only` Under Manual Block

`BrokerExecutionService.place_order` runs `AccountRiskFirewall.check` **before** checking
`reduce_only` (only the `kill_switch` check below it skips `reduce_only`). Therefore, while manual
block or emergency lock is active, external broker `reduce_only` close orders return **HTTP 423**
(`BrokerRiskBlockedError`), whereas paper signal `close-paper` still succeeds.

iOS handles this honestly:
- Surface the parsed FastAPI `detail` (never a raw JSON blob, never swallowed).
- When status is `423` during broker position close, display an explicit explanatory hint:
  the risk firewall is blocking broker orders server-side; user can temporarily lift manual block to
  close, or close in the exchange's native app.
- Do not change backend risk semantics in this iOS refactor.

### 3.2 Role Handling

When a `viewer` user attempts `T` operations (broker order/cancel, alert write, deployment control,
journal tag write), backend returns 403 with `detail`. iOS surfaces that `detail` in a persistent
banner on the page (not a disappearing toast alone) and never mutates local state optimistically
without rolling back on error.

## 4. Position & Order Closure Rules

Unified model `IOSPositionTarget` (pure value type, `Hashable`, `Identifiable`) represents four cases:

| Case | Source | Primary action(s) | Request |
| :--- | :--- | :--- | :--- |
| `.paperOpen` | `IOSPaperPositionItem` (`status == "open"`) | Close position | `POST /api/v2/signals/{signalId}/close-paper` (`signalId` from `pos.signalId`, fallback `pos.id` only if non-nil) |
| `.paperPending` | `IOSPaperPositionItem` (`status == "pending"`) | Cancel pending order | `DELETE /api/v2/brokers/orders/paper/{pos.id}` — **never** call `close-paper` on pending |
| `.brokerOpen` | `IOSBrokerPositionItem` | Close 25% / 50% / 100% | `POST /api/v2/brokers/orders` with `reduce_only: true`, `provider_name: pos.provider`, `side: pos.isShort ? "buy" : "sell"`, `qty: rounded(pos.qty * fraction)`, `order_type: "market"` |
| `.brokerOrder` | `IOSBrokerOrderItem` (open only) | Cancel order | `DELETE /api/v2/brokers/orders/{provider}/{orderId}?symbol={encodedSymbol}` |

- Broker `side` from `list_positions` is `"long"` or `"short"` with positive `qty` (`okx.py`).
- Open-order filter for broker orders is an **allowlist** of active statuses:
  `open`, `partially_filled`, `new`, `pending`, `working`, `accepted` (OKX history mixes in `filled` and
  `canceled` — those must never appear in the cancelable list).
- Broker position `id` is synthesized deterministically: `"\(provider)|\(symbol)|\(posSide ?? side)"`
  because backend overview positions carry no `id` field.
- Position management entry points:
  - Pulse position row tap → push `.positionDetail(target)` (shows entry/current/SL/TP, SL/TP progress
    bar, unrealized PnL in convention color, position value, actions with confirmation dialog).
  - Pulse position row quick action button → inline `confirmationDialog` (destructive role, shows exact
    qty/symbol/channel) without leaving Pulse.
  - `.positionDetail` close fractions (25% / 50% / 100%) and partial broker close call the exact APIs above.
- Safety gates on close/cancel:
  - Confirmation dialog is **always** required before submitting a close/cancel (prevents fat-finger taps).
  - When `env.accountMode == .live && env.biometricLiveGate` (or broker reduce/cancel in live channel),
    Face ID (`IOSBiometricGate.authenticate`) runs **before** the network call.
  - Live-channel destructive buttons show a visible `LIVE` badge and explicit label (e.g. `确认平仓 · LIVE`).
  - While `busy`, all action buttons disable and show a progress indicator. Double-tap cannot submit twice.
  - On success: success haptic, update `env.portfolioRevision += 1` (triggers Pulse/Strategies refresh),
    present a root non-blocking toast (`env.toastMessage`), and pop back to the list (or reload position detail).
  - On failure: error haptic, show full `detail` message in `IOSStatusBanner`, keep user on screen.

## 5. Navigation, Deep Links & Modal Contract

### 5.1 Single Router in `IOSAppEnvironment`

- `enum IOSRoute: Hashable`:
  - `.symbol(IOSSymbolInspection)` — `IOSSymbolInspection` is `Hashable` with **no random UUID**
    (`symbol`, `entryPrice`, `stopLoss`, `takeProfit` value equality).
  - `.signalDetail(String)` — signal UUID; loads via `GET /api/v2/signals/{uuid}`.
  - `.positionDetail(IOSPositionTarget)` — position / pending order management.
  - `.strategyReplay` — secondary screen hosting the animated strategy replay canvas (explicitly
    labeled as illustrative replay, moved off the primary Strategy Arena surface).
- `enum IOSOpportunitiesSegment: Int, CaseIterable, Identifiable, Hashable`:
  - `signals = 0` (`信号`), `news = 1` (`快讯`), `radar = 2` (`雷达`), `alerts = 3` (`提醒`).
  - Replaces raw `Int` segment indices across `env`, views, and deep links.
- `IOSAppEnvironment` owns:
  - `var navigationPaths: [IOSTab: [IOSRoute]]` (initialized for all 4 tabs)
  - `func navigate(to route: IOSRoute, in tab: IOSTab? = nil)` (appends to target tab path; defaults to `selectedTab`)
  - `func popToRoot(in tab: IOSTab)`
  - `var activeSheet: IOSSheet?`
  - `func present(_ sheet: IOSSheet)` and `func dismissSheet()`
  - `var toastMessage: String?` (auto-dismissed after ~2.8s, non-blocking, never covers critical buttons)
- `IOSRoute` and `IOSOpportunitiesSegment` are the only navigation types; `showProfileSheet`,
  `inspectedSymbol`, `followOpportunityDraft`, and the three separate root `.sheet` modifiers are removed.

### 5.2 Single Root Sheet

`enum IOSSheet: Identifiable` with stable `id`:
- `.profile`
- `.follow(IOSFollowDraft)` — follow / order ticket sheet (`IOSFollowExecutionSheet`)
- `.alertEditor(symbol: String?, referencePrice: Double?)` — the **single** alert editor used both by
  Opportunities → Alerts "+" and by Symbol Detail → 价格告警 (replaces the duplicate private
  `IOSQuickSymbolAlertSheet`). Lives in root sheet, so no sheet-in-sheet.
- `.journalTag(IOSJournalTradeItem)` — journal review tag editor, hosted at root; on save increments
  `env.journalRevision` so `ShieldViewModel` reloads journal.

`IOSRootView` attaches **exactly one** `.sheet(item: $env.activeSheet)` on the root container. Each
sheet's content has its own internal `NavigationStack` for form chrome (allowed because its presenter
is the root window content, not another sheet). Feature root views (`IOSPulseView`, `IOSOpportunitiesView`,
etc.) **do not** declare their own `NavigationStack` — `IOSRootView` wraps each tab's root view in
`NavigationStack(path: tabPathBinding)` with `.navigationDestination(for: IOSRoute.self)` registered
once per stack. Pushed detail views (`IOSSymbolDetailView`, `IOSSignalDetailView`,
`IOSPositionDetailView`, replay view) have **no** inner `NavigationStack` and **no** custom "关闭" back
button (they use native navigation bar back buttons).

### 5.3 Deep Links (`IOSDeepLinkParser`)

Pure, `nonisolated` testable parser `IOSDeepLinkParser.parse(_ url: URL) -> IOSDeepLinkDestination?`:

- `alphaloop://signal/{uuid}` (also `alphaloop://signal?id={uuid}` or `alphaloop:///signal/{uuid}`) →
  `.signal(uuid)` → select `.opportunities` tab, set `navigationPaths[.opportunities] = [.signalDetail(uuid)]`.
  Fixes current bug where `signal` host fell through to `default` and did nothing.
- `alphaloop://symbol/{symbol}` (path `-` converted to `/` only when no `/` present; also `?symbol=`)
  → `.symbol(symbol)` → push `.symbol(IOSSymbolInspection(symbol:...))` on `selectedTab` (or pulse).
- `alphaloop://alerts` → `.opportunities(.alerts)`; `alphaloop://alerts/new?symbol=...` → switch to
  opportunities `.alerts` and present `.alertEditor(symbol:referencePrice:)`.
- `alphaloop://radar`, `alphaloop://scanner` → `.opportunities(.radar)`;
  `alphaloop://news`, `alphaloop://wire`, `alphaloop://digest` → `.opportunities(.news)`;
  `alphaloop://opportunities`, `alphaloop://signals`, `alphaloop://research` → `.opportunities(.signals)`.
- `alphaloop://order?symbol=...&side=...`, `alphaloop://follow?...` → select `.opportunities` and
  present `.follow(...)` sheet directly.
- `pulse`/`home`/`dashboard` → `.tab(.pulse)`; `strategies`/`arena`/`trade`/`execution` → `.tab(.strategies)`;
  `shield`/`risk`/`emergency` → `.tab(.shield)`.
- Non-`alphaloop` scheme or unknown host → `nil` (no-op).
- If deep link arrives while unauthenticated (or before session restore finishes), store in
  `env.pendingDeepLinkURL`; consume it immediately after login / session restore succeeds.
  `IOSQuickActionsDelegate.pendingDeepLink` is also consumed after authentication.

## 6. MVVM & State Governance

### 6.1 Architecture

- All network calls go through domain API structs in `macos-app/AlphaLoopIOS/Services/`:
  - `IOSBrokerAPI`, `IOSSignalAPI`, `IOSAlertAPI`, `IOSDeploymentAPI`, `IOSResearchAPI`,
    `IOSMarketAPI`, `IOSJournalAPI` — each holds `let client: any NetworkClientProtocol` (protocol,
    not concrete `LiveNetworkClient`, so tests inject a route-table stub) and `baseURL` comes from `client.baseURL`.
  - Shared query builder `IOSAPIQuery.endpoint(_ path: String, items: [URLQueryItem])` builds
    `URLComponents` `percentEncodedQuery` so `/` in `BTC/USDT` is encoded as `%2F` and never double-encoded
    by `LiveNetworkClient.buildURL`.
  - Market inference unified in one pure function `IOSMarketInference.market(for:)` used by
    `IOSAppEnvironment.inferMarket`, `IOSSymbolDetailView`, and `IOSFollowExecutionSheet` (handles
    `.SH`/`.SZ`/`.BJ`, 6-digit codes, `.HK`, `/` or `USDT`/`USDC`/`FDUSD`, else `us_stock`).
  - `IOSMobileAPI.swift` and the iOS usage of `APIExecutionBFF` are **deleted**.
- Page ViewModels in `macos-app/AlphaLoopIOS/ViewModels/`, all `@MainActor @Observable final class`,
  initialized with `IOSAppEnvironment` or `any NetworkClientProtocol` + mode:
  - `PulseViewModel`, `StrategyBotsViewModel`, `OpportunitiesViewModel`, `ShieldViewModel`,
    `SymbolDetailViewModel`, `SignalDetailViewModel`, `PositionDetailViewModel`.
  - Order sizing math stays in a pure `IOSOrderSizing` helper (unit-testable on macOS without UIKit) +
    the follow sheet keeps its interactive controls driven by computed state.
- View state contract:
  - Every section tracks errors explicitly via `sectionErrors: [String: String]` and optional global
    `loadError: String?`. **Errors never render as an empty list** (`IOSEmptyStateView` is only shown
    when the request succeeded and returned 0 items, or a genuine empty state applies).
  - Cached/stale data remains visible while refreshing or when a background refresh fails (shows
    "数据可能不是最新 · 重试" banner instead of clearing the screen).
  - Pulse offline snapshot: when initial load fails due to network error and cached
    `IOSPulseCacheSnapshot` exists for the current `accountMode`, display cached equity/PnL with a
    visible "离线缓存 · HH:mm" badge. Never apply a paper snapshot to live mode.
- Loading & polling:
  - Each page has **one** `.task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)")`
    modifier on its root view that calls `await viewModel.runLifecycle(...)`. SwiftUI cancels that task
    automatically when the tab disappears or mode/server changes.
  - Inside the VM lifecycle: `await refresh(force: true)` for initial appearance, then loop with
    `Task.sleep(for: .seconds(20))` calling `refresh(force: false)` (for paper positions `refresh=false`
    avoids forced server MTM recomputation every 20s; pull-to-refresh `.refreshable` calls
    `refresh(force: true)`).
  - Single-flight: `refreshTask: Task<Void, Never>?` — concurrent `refresh` calls coalesce onto the
    existing task unless `force` restarts after cancellation. `isInitialLoading` only true when no data
    has loaded yet; background refreshes never toggle full-screen spinners.

### 6.2 Strict Mode Filtering (Bots & Positions)

`StrategyBotsViewModel.modeDeployments` (pure static function `filterDeployments(_:mode:)` for testing):
- Paper channel: `executionMode` (lowercased, defaulting to `"paper"` when nil) `== "paper"`
  **and** `brokerProvider.lowercased() != "live"`.
- Live channel: `executionMode` (lowercased) `!= "paper"` **and** `brokerProvider.lowercased() != "paper"`.
- **Never** falls back to the unfiltered array. Empty result renders `IOSEmptyStateView`
  ("当前通道暂无策略机器人" + explanation + button to switch channel or auto-discover on paper).
- Strategy runs filter by `run.mode == "paper"` for paper channel, `!= "paper"` for live channel.
- Closed-trade "落袋战绩" is **not** duplicated as a second unlabeled ledger on Strategies — Strategy
  Arena shows deployment-level realized PnL + recent run ledger events, and provides a row/button
  "查看完整交易复盘" that switches to `Shield` tab journal (single source of truth for trade journal).

### 6.3 WebSocket & Push Invalidation

- `IOSRealtimeSocket` subscribes to real backend broadcast channels:
  `signal_new`, `notifications`, `risk_alert`, `price_alert`, `risk`
  (removes `kpi_update` and `dryrun_status`, which have zero backend broadcasters).
- Keeps `onChannelEvent` for local notification banners / badge count (notifications only fire from
  real push channels; avoid double-posting both `signal_new` and a `notifications` mirror for the same
  event within a short window — deduplicate notifications with identical `symbol`+`direction` or
  title within 3 seconds).
- Publishes domain-scoped change counters:
  - `signalRevision: Int` (increments on `signal_new` / `notifications` signal frames)
  - `riskRevision: Int` (increments on `risk_alert` / `risk` / `price_alert` frames)
- ViewModels subscribe via `.onChange(of: env.realtimeSocket.signalRevision)` (and `riskRevision` on
  Pulse/Shield) to schedule **debounced** refreshes (~0.9s coalescing via cancellable `debounceTask`)
  of only the affected domain (signals/risk/positions), never an un-debounced full `loadAll()` per frame.
- `connect(client:)` accepts `any NetworkClientProtocol` so `IOSAppEnvironment.client` can be a
  protocol (or `LiveNetworkClient` wrapper) and tests can inject stubs. `IOSAppEnvironment.client` is
  typed `any NetworkClientProtocol` for API calls, with `liveClient` computed property / concrete
  accessor where needed; simplest: keep `client: LiveNetworkClient` on `IOSAppEnvironment` for production
  and give ViewModels an initializer taking `any NetworkClientProtocol` defaulting to `env.client`.
  This keeps `IOSRealtimeSocket` unchanged in concrete type while ViewModels depend only on protocol.

## 7. Data Layer Bug Fixes Included

1. `NetworkClient.swift` (shared with macOS):
   - `postForm` sends `Authorization: Bearer <token>` header when token exists.
   - All HTTP methods (`get`, `post`, `postForm`, `put`, `patch`, `delete`) share one internal request
     performer (fixes `delete` divergence and missing JSON error parsing).
   - Non-2xx errors parse FastAPI `detail` (string, or validation array of `{loc, msg}` joined into a
     readable string) and fallback `message` field before falling back to truncated raw body (max 200
     chars). Static helper `APIError.parseDetailMessage(from:statusCode:)` is pure & unit-tested.
   - Transport failures (`URLError`) throw `APIError.networkError` (previously escaped raw).
   - 401 handling with a single-flight `TokenRefreshCoordinator` (`actor`):
     - Concurrent 401s share one refresh `Task`.
     - If Keychain `accessToken` already differs from the token that failed (another request already
       refreshed), skip refresh and retry immediately with current token.
     - On refresh failure (non-2xx or decode error), clear Keychain tokens once and post
       `Notification.Name.alphaLoopSessionExpired`; `IOSRootView` listens and calls `authState.logout()`
       + `env.stopRealtime()` so UI returns to login instead of silently failing every subsequent call.
     - Endpoints under `/auth/login`, `/auth/register`, `/auth/refresh` never trigger a refresh loop on 401.
   - URL building preserves `percentEncodedQuery` (already correct in `buildURL` — keep it).
2. `APIRiskBFF.swift` (shared with macOS):
   - `RiskOverviewBFFResponse.activeLocks` becomes `[ActiveLockResponse]` (`lock`, `reason?`, `tenantId?`).
   - Custom `init(from:)` in extensions (preserves memberwise initializers) for `ActiveLockResponse`,
     `RiskGuardResponse` (tolerates `id` instead of `key` and missing optional stats, as preview mock and
     some aggregators return partial fields), and `RiskOverviewBFFResponse` (`decodeIfPresent` defaults).
   - Updates macOS `RiskCenterView` (`$0.lock`) and `RiskProtocolComponents` (`ActiveLockResponse` param)
     plus iOS Pulse/Shield usages so both platforms compile and `manual_block` checks actually work.
3. `APIRiskBFF` `available_actions`: `AvailableActionResponse` comes from `BFFResponse.swift` — include
   `BFFResponse.swift` in iOS target (or verify where `AvailableActionResponse` is declared during PR1 build).

## 8. Visual Design System & Price-Color Convention

### 8.1 Tokens (`IOSTheme.swift`)

- Colors (unchanged core palette): `background #000000`, `card #111318`, `surface #171A21`,
  `surfaceElevated #1F232C`, `accent #E5A93C`, `onAccent #090B0E`, `text #F2F4F7`,
  `textSecondary #8E95A2`, `textMuted #5E6573`, `bull #16C784`, `bear #EA3943`, `warning #F59E0B`, `info #60A5FA`.
  Add fixed semantic safety aliases: `riskSafe = bull`, `riskDanger = bear` (never flipped by red-up).
- `enum IOSSpacing`: `xxs = 4`, `xs = 8`, `sm = 12`, `md = 16`, `lg = 20`, `xl = 24`, `xxl = 32`.
  (Existing 14/16/20 paddings migrate to these; remove ad-hoc `.padding(.bottom, 100)` in favor of
  `.padding(.bottom, IOSSpacing.xl)` since tabs use system `TabView` safe area.)
- `enum IOSRadius`: `sm = 8`, `md = 12`, `lg = 16`. `.iosCard` defaults to `IOSRadius.md` (12) or `lg`
  consistently (use `12` for inner surfaces, `16` for primary cards — single `.iosCard` entry point).
- Typography (`IOSTheme` font tokens, **integer point sizes only**, numeric tokens carry `.monospaced()` /
  `.monospacedDigit()` at call sites via `PnLText` / metric views):
  - `heroNumber` 34 bold rounded, `title` 28 bold, `cardTitle` 17 semibold, `sectionTitle` 15 semibold,
    `bodyText` 14 regular, `bodyStrong` 14 semibold, `captionText` 12 regular, `monoLabel` 11 medium mono,
    `mono` 12 medium mono, `monoMetric` 15 semibold mono, `badge` 11 semibold mono.
  - Migrate hardcoded `.font(.system(size:))` across iOS views to these tokens (no half-point sizes).

### 8.2 Shared Components (`macos-app/AlphaLoopIOS/DesignSystem/IOSComponents.swift`)

- `PnLText`: renders signed USD / percentage / custom value with `.monospacedDigit()`, colored via
  `color` passed from caller (convention-aware `env.gainColor(for:)` for PnL/change, fixed semantic for risk).
- `MetricTile`: label + value + optional subtitle/trend in matte `surface` box (`IOSRadius.sm`).
- `IOSBadge` (and keep `ObsidianPill` delegating to it so existing call sites compile while migrating):
  integer `badge` font, radius `sm`/6, flat tinted background (no glass).
- Button styles:
  - `IOSPrimaryButtonStyle` (accent fill, `onAccent` text, min height 44, `IOSRadius.md`, disabled opacity)
  - `IOSSecondaryButtonStyle` (`surfaceElevated` fill, `text` foreground, hairline border, min height 44)
  - `IOSDestructiveButtonStyle` (`bear` tint background/stroke, `bear` text, min height 44)
- `IOSStatusBanner`: `enum Kind { case error, success, warning, info }`, icon + message + optional
  trailing action (`重试` / dismiss). Replaces the 4+ copy-pasted `Text(error).iosCard(...)` blocks.
- `IOSEmptyStateView`: SF Symbol icon, title, message, optional action button (`>= 44pt`).
- `IOSSkeletonRows`: 3–5 placeholder rows using `.redacted(reason: .placeholder)` — shown only during
  initial load when no data exists (never replace existing data with skeletons on refresh).
- `IOSModeSwitchCurtainView` & `IOSAccountModeStrip`: keep mode transition & accessible labels; convert
  mode strip to matte capsule (`surfaceElevated` track, solid accent thumb) — remove Liquid Glass from
  primary mode switching chrome.
- `IOSLiquidGlass.swift` cleaned: rename to matte-only `IOSMatteSurfaces.swift` (or keep file with matte
  types only) removing `IOSLiquidGlassCapsuleModifier`, `IOSGlassGroup`, `liquidGlassCard`,
  `liquidGlassCapsule`. Keep `IOSLiquidGlassBackdrop` name as typealias to `IOSMatteBackdrop` or update
  `IOSTheme.backgroundView` directly to `IOSMatteBackdrop`.

### 8.3 Price-Color Convention (`gainColor`)

- All price changes (`24h%`, candle bar up/down, OHLC change), position `pnlUsdt` / `pnlPct`, realized
  PnL, deployment `realizedPnl`, journal trade PnL, calendar PnL cells, equity curve delta **must** use
  `env.gainColor(for:)` (or `IOSTheme.gainColor(_:convention:)` for non-view helpers).
  Fixes hardcoded `IOSTheme.bull` / `IOSTheme.bear` on PnL in charts/cards so `红涨绿跌` works everywhere.
- Fixed semantic colors that **must not** invert:
  - Risk guard states, E-STOP / lock status, risk banners (`riskDanger`/`riskSafe`/`warning`).
  - Position direction tag "多/空" can use convention-aware colors when it also represents expected
    directional profit (long = up color, short = down color — document as directional gain convention);
    to avoid confusion, side badges use neutral `info`/`textSecondary` or convention-aware long/short
    consistently (use convention-aware for side badges since long profits on up, short profits on down).
  - `IOSSLTPProgressBar` labels: SL marker uses fixed `riskDanger`, TP marker uses convention up color —
    actually for `红涨绿跌` users read SL/TP as risk/target, so keep SL label `riskDanger` and TP label
    convention-aware `env.gainColor(for: 1)`; keep bar legible in both conventions.

## 9. Localization (L10n) Contract

- Root cause: `L10n.current` uses `MainActor.assumeIsolated` to read `SettingsState.shared.language`
  (crashes off main thread), and `SettingsState.language` has no local persistence (Picker writes
  `$settings.language` directly and resets to `.zhCN` on next launch).
- Fix (shared files, macOS-safe):
  - `SettingsState` stores language in `UserDefaults` under key `"app.language"` (`languageDefaultsKey`):
    - `init()` restores from `UserDefaults` (default `.zhCN`).
    - `language` `didSet` writes `UserDefaults` and calls `scheduleSave()` unless `suppressRemoteSync`
      is set (used by `loadFromBackend()` so pulling server settings doesn't echo PUT back).
  - `L10n.current` becomes `nonisolated static var current: Language` reading
    `UserDefaults.standard.string(forKey: SettingsState.languageDefaultsKey)` directly (thread-safe,
    always in sync because `SettingsState.didSet` writes synchronously before observers re-render).
    `L10n.zh(_:en:)` is `nonisolated` and never calls `MainActor.assumeIsolated`.
  - `IOSProfileSheet` binds language Picker to `$settings.language` (now persisted + debounced backend
    save) and applies `.id(settings.language)` on the authenticated root container in `IOSRootView` so
    switching language immediately re-renders every `L10n.IOS` / `L10n.Common` string.
  - New `macos-app/AlphaLoop/Localization/L10n+IOS.swift`: `extension L10n { enum IOS { ... } }` (plus
    nested enums like `Tabs`, `Common`, `Pulse`, `Strategies`, `Opportunities`, `Shield`, `Follow`,
    `Alerts`, `Detail`, `Errors` if cleaner — keep flat-ish `L10n.IOS.*` organized with MARK sections for
    grep-ability). All user-visible strings on iOS views and ViewModel error/status messages use
    `L10n.IOS.*` (or `L10n.Common.*`).
  - Chinese defaults match existing UI strings and test labels:
    - Tabs: `态势`, `策略实况`, `机会`, `风控`
    - Shield buttons: `禁止新开仓`, `Face ID 解除禁止新开仓`
    - Profile sheet sections: `账户与租户`, `iOS 原生能力`, title `设置`, Pulse toolbar accessibility label `设置`
    - Follow sheet close accessibility: keep button `关闭` or native cancel (`关闭` label preserved for UITest).

## 10. Engineering Diet (`project.yml` & `.xcodeproj`)

- Remove stale tracked `macos-app/AlphaLoopIOS.xcodeproj` from git working tree (`rm -rf`; `.gitignore`
  already ignores `*.xcodeproj/`). Always regenerate via `cd macos-app && xcodegen generate --spec project.yml`.
  Update `macos-app/IOS.md` and CI workflows only if needed (CI already runs `xcodegen` before `xcodebuild`).
- `project.yml` `AlphaLoopIOS` sources diet:
  - Remove `AlphaLoop/ViewModels` entirely (21 files including WebKit `CanvasWebViewModel`; 0 used by iOS).
  - Remove `AlphaLoop/DesignSystem` directory; include only `AlphaLoop/DesignSystem/DesignTokens.swift`
    (for `Color(hex:)` — verify no AppKit imports; or inline `Color(hex:)` if needed).
  - `AlphaLoop/State`: include only `AuthState.swift` and `SettingsState.swift` (exclude `AppState.swift`).
  - `AlphaLoop/Models`: include `Types.swift`, `Enums.swift`, `BacktestTypes.swift` (all pure Foundation;
    verify `DryrunTypes.swift` only if referenced).
  - `AlphaLoop/Localization`: keep directory (pure string enums, fast to compile) + new `L10n+IOS.swift`.
  - `AlphaLoop/Services`: include **only** `NetworkClient.swift`, `APIAuth.swift`, `APISettings.swift`,
    `APIRiskBFF.swift`, `APIEmergency.swift`, `BFFResponse.swift` (plus `APIOverview.swift` only if Pulse
    still uses it — Pulse uses `IOSJournalOverviewResponse` equity curve and paper/broker account APIs,
    so drop `APIOverview.swift` and `APIExecutionBFF.swift` from iOS if unused). Verify with `xcodebuild`.
  - Set `TARGETED_DEVICE_FAMILY: "1"` on `AlphaLoopIOS` and `AlphaLoopLiveActivity` (iPhone layouts; iPad
    renders in compatibility mode cleanly rather than stretched iPhone layouts).
- New unit-test bundle `AlphaLoopIOSTests` (`type: bundle.unit-test`, sources `AlphaLoopIOSTests`,
  `GENERATE_INFOPLIST_FILE: YES`, `BUNDLE_LOADER`/`TEST_HOST` standard for hosted unit tests, depends on
  `AlphaLoopIOS`), added to scheme `AlphaLoopIOS` `build` (`[test]`) and `test` targets alongside
  `AlphaLoopIOSUITests`.

## 11. Testing & Verification Plan

### 11.1 Unit Tests (`macos-app/AlphaLoopIOSTests/`)

Route-table stub `StubNetworkClient: NetworkClientProtocol` records every request
`(method, endpoint, bodyData)` and returns queued/canned JSON `Data` decoded to `T` (or throws configured
`APIError`). `body` is encoded with `JSONEncoder` into a dictionary for assertions.

Tests to implement:
1. Market inference (`IOSMarketInference.market(for:)`): BTC/USDT, 300750.SZ, 688981.SH, 430047.BJ,
   00700.HK, NVDA, 6-digit `600519` → expected market strings.
2. Scanner decoding: `change_24h_pct` decoded into `changePct24h`, `sector_name` into sector label,
   `price` into `effectivePrice`; hit `tags` decoded.
3. Risk locks decoding: `active_locks` with integer `tenant_id` decodes without `typeMismatch`;
   `isBlocked` (`contains { $0.lock == "manual_block" }`) true; guards with `id` instead of `key` decode.
4. `APIError` detail parser: string detail, validation array detail (`loc` + `msg` join), missing detail
   fallback truncation.
5. Deep link parser: `alphaloop://signal/<uuid>` → `.signal(uuid)`; `?id=` variant; `alerts` → `.opportunities(.alerts)`;
   `news` → `.opportunities(.news)`; `radar` → `.opportunities(.radar)`; `follow?symbol=ETH/USDT&side=sell` →
   `.follow(...)`; `symbol/BTC-USDT` → `.symbol("BTC/USDT")`; invalid scheme → `nil`.
6. Strict bot filtering: mixed paper + live + `broker_demo` deployments → paper channel never returns
   live bots; live channel never returns paper bots; no cross-mode fallback when list is empty.
7. Close / cancel API request correctness (via `IOSBrokerAPI` + stub):
   - Paper open close → POST `/api/v2/signals/{signalId}/close-paper` with `signalId` (not position UUID)
     and body `reason`.
   - Paper pending cancel → DELETE `/api/v2/brokers/orders/paper/{pos.id}` (not `close-paper`).
   - Broker close 50% of short `qty=2.0` → POST `/api/v2/brokers/orders` with `reduce_only == true`,
     `side == "buy"`, `qty == 1.0`, `provider_name == "okx"`; long close uses `side == "sell"`.
   - Broker order cancel → DELETE path contains `/api/v2/brokers/orders/okx/<id>` and query `symbol=BTC%2FUSDT`.
   - Open-order status filtering excludes `filled` / `canceled`.
8. Alert CRUD via API + VM: create POSTs valid 7 `condition_type` + payload, toggle PATCHes `{enabled}`
   and rolls back on HTTP 403/422 error with error banner, delete DELETEs and removes row only on success.
9. ViewModel failure ≠ fake empty: stub returning 500 on signals keeps `sectionErrors` non-empty and
   does **not** show "empty opportunities" success state; cached Pulse snapshot used on offline error
   with `usingCachedData == true` and matching mode only.
10. `TokenRefreshCoordinator` single-flight & stale-token logic (test via pure coordinator with injected
    refresh closure: N concurrent callers → exactly 1 underlying refresh invocation).
11. Order sizing math: `IOSOrderSizing` R-multiple budget, crypto/A-share lot rounding, R:R computation.

Because the local machine currently has Xcode 26.5 at `/Users/mr_csx/Downloads/Xcode.app` **without any
installed iOS Simulator runtime** (`simctl list runtimes` is empty), verification locally runs:
- iOS `xcodebuild build` and `xcodebuild build-for-testing` against `-sdk iphonesimulator -destination
  'generic/platform=iOS Simulator'` (needs SDK only, works without simulator runtime).
- Pure logic + VM + API unit tests are also compiled and executed on macOS via a small SwiftPM test
  harness (or `swift test` on macOS target for shared tests) so tests genuinely execute, not just compile.
- In CI (GitHub macOS runners with simulator runtimes), `xcodebuild test` runs both `AlphaLoopIOSTests`
  and `AlphaLoopIOSUITests`.

### 11.2 UI Tests & Preview Mock Server

- Update `scripts/ios_preview_mock_server.py` (used by `.github/workflows/ios-simulator-preview.yml`):
  - Serve `/api/v2/manipulation/radar` (in addition to legacy `/api/manipulation/radar` for safety).
  - Serve `/api/v2/brokers/overview` (`accounts`, open `positions`, open+history `orders`, `errors`).
  - Serve `GET /api/v2/signals/{id}` detail (`reasoning`, `trigger_condition`, `current_state`) while
    keeping `/api/v2/signals` bare array.
  - Serve `GET/POST /api/v2/alerts-v2`, `PATCH/DELETE /api/v2/alerts-v2/{id}` with **in-memory state** so
    toggle/create/delete work in UI tests (seed 2 realistic alert rules so Alerts segment is populated).
  - Handle `POST /api/v2/signals/{id}/close-paper` (marks matching position closed in memory),
    `DELETE /api/v2/brokers/orders/paper/{id}` (cancels pending), `POST /api/v2/signals/{id}/observe-paper`,
    `/archive`, `/push-order-ticket`, `/api/v2/signals/auto-discover`, `/api/v2/brokers/position-size`,
    `POST /api/ai-research/v2/runs` + `/execute` (async 202), `/api/risk/block-new-entries`,
    `/api/risk/unblock`, `/api/v2/emergency/stop` (mutating `active_locks` in memory with integer
    `tenant_id` to mirror real backend!), `/api/v2/execution/deployments/{id}/{action}` (`{deployment, action}`).
  - Make `/api/risk/overview` guards include all keys (`key`, `label`, `current_value`, `limit_value`,
    `remaining_pct`, `status`, `reason_codes`) — plus custom decoder handles partial shapes anyway.
  - Support paper `pending` position in seed data so pending cancel can be tested end-to-end in mock.
- iOS UI test support: `IOSConfig.apiBaseURL` already reads `UserDefaults` `"apiBaseURL"`, which picks up
  `-apiBaseURL http://127.0.0.1:8000` launch argument automatically. For `testLoginAndFourTabQuantNavigation`
  (which CI runs against whatever is or isn't at `127.0.0.1:8000`):
  - CI `macos-app` job does **not** start a backend on port 8000. Currently the test only passes if login
    somehow succeeds or... inspect `IOSRootView` auto-login behavior: `authState.restoreSession` with
    `-autoLoginEmail` — check `IOSRootView` logic: it calls `authState.login(...)` and only enters
    `mainTabs` when `authState.isAuthenticated`. Without a backend on `127.0.0.1:8000`, login fails and
    `mainTabs` never appears! So existing `testLoginAndFourTabQuantNavigation` **requires** either a
    running backend or a deterministic UITest mock mode.
  - Solution: add a DEBUG-only `-uiTestMockMode` launch argument (or auto-enabled when
    `-autoLoginEmail` is passed **and** a special `-uiTestStubNetwork` flag is set) that wires a
    deterministic in-process `NetworkClientProtocol` stub (`IOSUITestStubNetworkClient` under `#if DEBUG`
    in `AlphaLoopIOS`, pure Foundation + JSON fixtures) into `IOSAppEnvironment` and seeds `AuthState`
    as authenticated (`AuthState(authenticated: true)`), with `/auth/login` returning a valid
    `TokenResponse` in `LiveNetworkClient`... simplest and cleanest: in `IOSRootView` (or `IOSAppEnvironment.init`),
    when `#if DEBUG` and `UserDefaults.standard.bool(forKey: "uiTestMockMode")` is true:
    - Create `IOSAppEnvironment(networkClient: IOSUITestStubNetworkClient(...))` (inject client into `env.init`).
    - Initialize `AuthState(authenticated: false)` then immediately `authState.user = ...; authState.isAuthenticated = true` (via internal DEBUG helper `authState.injectPreviewUser()` or passing `AuthState` into `IOSRootView` initial state).
    - Skip real WebSocket connect in mock mode.
    - Stub client serves all iOS endpoints from in-memory JSON dictionaries (shares the same fixture
      JSON dictionary literal file compiled only in iOS target `#if DEBUG`, or generates `Data` on the fly).
    Then update `AlphaLoopIOSUITests` to pass `-uiTestMockMode YES` (and keep `-apiBaseURL http://127.0.0.1:8000`
    for screenshot workflow where the Python mock server is also fine — actually using `-uiTestMockMode`
    for **both** `testLoginAndFourTabQuantNavigation` and `testCaptureSimulatorPreviews` makes both 100%
    deterministic, offline-capable, stateful, and CI-safe regardless of Python server startup! Keep
    `scripts/ios_preview_mock_server.py` updated too in case manual preview uses it, and keep
    `ios-simulator-preview.yml` working unchanged).
  - Preserve UITest assertions: nav bar titles `态势`, `策略实况`, `机会`, `风控`; button `禁止新开仓` or
    `Face ID 解除禁止新开仓`; profile toolbar button accessibility label `设置`; profile sheet static
    texts `账户与租户` and `iOS 原生能力`; follow sheet close button `关闭`.
  - Add UI test journeys (using `uiTestMockMode`):
    - Open position → position detail → close 100% → confirm → position disappears / success toast.
    - Alerts segment → toggle a rule → delete a rule via swipe/button → create new alert via sheet → appears in list.
    - Deep link `alphaloop://signal/<seed-uuid>` handled via `onOpenURL` / direct URL test if reachable, or
      unit-tested parser + navigation handler test.

## 12. Out of Scope & Non-Goals

- No backend code or DB schema changes (backend `reduce_only` firewall interaction documented in §3.1 only).
- No Web frontend or canvas-web changes.
- No macOS native UI redesign (`AlphaLoop/` macOS views only receive the minimal type fixes needed for
  `APIRiskBFF.activeLocks` compilation, and `NetworkClient` improvements benefit macOS transparently).
- No `git commit`, `git push`, or GitHub PR creation (user requested working-tree implementation).

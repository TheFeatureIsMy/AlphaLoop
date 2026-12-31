# iOS App (`AlphaLoopIOS`) — Obsidian Amber Quant Companion

AlphaLoop iOS is an away-from-desk **Command & Pulse Companion** built with SwiftUI
(`iOS 17.0+`, iPhone-first `TARGETED_DEVICE_FAMILY = 1`). Its governing specification is
[2027-01-01-ios-companion-refactor-design.md](../docs/superpowers/specs/2027-01-01-ios-companion-refactor-design.md),
which supersedes `2026-12-29-ios-native-companion-redesign-design.md`.

Visual identity is **Obsidian Amber (`#E5A93C`) on OLED matte black** with Apple HIG
typography and hairlines — intentionally distinct from Web's VOLT lime theme.

## Build

Always generate the Xcode project with XcodeGen (`.xcodeproj` is gitignored and must not be committed):

```bash
cd macos-app
xcodegen generate --spec project.yml

xcodebuild -project AlphaLoopIOS.xcodeproj \
  -scheme AlphaLoopIOS \
  -sdk iphonesimulator \
  -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath .iosbuild \
  CODE_SIGNING_ALLOWED=NO build
```

- **Debug** builds default to `http://127.0.0.1:8000` (Simulator → Mac host).
- **Release** builds default to `https://api.novspaceai.xyz`.
- Users can hot-swap the server URL on the Login screen or in **Profile & Settings**
  (`updateServerURL` validates `http(s)` and reconnects WebSocket).
- Passing `-apiBaseURL http://127.0.0.1:8000` as a launch argument also overrides the base URL
  via `UserDefaults` (`IOSConfig.apiBaseURL`).

## Information Architecture (v4.0 Four Pillars + Profile Sheet)

There is **no retail `交易` bottom tab**. Position and order management live where context is
relevant (Pulse and detail screens), and alert rules live inside Opportunities:

1. **`态势` (Pulse)** — Channel-aware hero equity (internal paper ledger in Paper, external broker
   accounts in Live), 7-day equity curve, risk/offline status banners, open positions with SL/TP
   progress bars and **tap-to-manage** (close / reduce / inspect SL/TP) plus pending paper order
   cancellation, active strategy summary, offline snapshot fallback (`ios.pulseCacheSnapshot.v1`).
2. **`策略实况` (Strategy Bots)** — **Strictly mode-filtered** managed deployments (`paper` channel
   never shows live bots, `live` channel never falls back to paper bots), `pause` / `resume` / `stop` /
   `run-now` controls with confirmation, deployment PnL and run ledger summary, current-channel
   positions, and a link into Shield's Trading Journal for full trade review. The illustrative
   strategy replay animation lives on a secondary pushed route (never on the primary list).
3. **`机会` (Opportunities)** — Four segments (`IOSOpportunitiesSegment`):
   - `信号` (Signals): signal queue, paper observe, quick follow / order ticket sheet, archive,
     push order ticket, auto-discover, and pushed signal detail (`GET /api/v2/signals/{uuid}`).
   - `快讯` (News): AI hotspots digest + timeline with per-symbol follow / detail actions.
   - `雷达` (Radar): manipulation radar (`/api/v2/manipulation/radar`) and market scanner
     (`change_24h_pct`, `sector_name`).
   - `提醒` (Alerts): full alert rule management — list with unit-aware condition labels, enable
     toggle (`PATCH /api/v2/alerts-v2/{id}` with rollback on failure), delete (`DELETE`), and a
     unified create sheet (`IOSSheet.alertEditor`) covering all 7 backend condition types.
4. **`风控` (Shield)** — Persistent `禁止新开仓` / Face ID unblock (`/api/risk/block-new-entries`,
   `/api/risk/unblock`), fail-safe slide-to-emergency-stop (`POST /api/v2/emergency/stop` + Face ID +
   haptics; backend already persists manual block), risk guard utilization bars, multi-market
   capability status, and a trading journal (21-day PnL heatmap, equity curve, daily bars, setup/mistake
   tagging via root sheet) filtered by current account mode.

## Execution Channels (`paper` vs `live`)

- `IOSAccountMode` has two values: `.paper` and `.live`. `broker_demo` is **not** a separate order API:
  backend `BrokerOrderRequest` has no `account_mode`, and demo vs real is decided by each broker
  `ProviderConfig.config.mode` on the server. External broker cards surface that broker `mode` badge.
- **Paper channel** uses AlphaLoop's internal unified paper ledger:
  `GET /api/v2/brokers/paper/account` and `GET /api/v2/signals/paper-positions`.
- **Live channel** uses configured external brokers via `GET /api/v2/brokers/overview` (login-only;
  never calls Freqtrade-dedicated `/api/execution/*` endpoints which return 403 for non-dedicated tenants).
- Position close / cancel contract:
  - Paper open position close → `POST /api/v2/signals/{signalId}/close-paper` (`signalId` = `pos.signalId`).
  - Paper pending order cancel → `DELETE /api/v2/brokers/orders/paper/{positionId}` (pending only).
  - Broker position close/reduce → `POST /api/v2/brokers/orders` with `provider_name`, inverted `side`,
    fraction `qty`, `order_type: "market"`, `reduce_only: true`.
  - Broker order cancel → `DELETE /api/v2/brokers/orders/{provider}/{orderId}?symbol={encodedSymbol}`.
- Close/cancel always show a confirmation dialog; live channel adds Face ID (`biometricLiveGate`) and
  a visible `LIVE` badge. Backend errors (403 role, 423 risk firewall block on broker `reduce_only`,
  422 non-pending cancel) are surfaced verbatim from FastAPI `detail` — never swallowed or faked.

## Architecture

- **MVVM**: Page state lives in `@MainActor @Observable` ViewModels (`AlphaLoopIOS/ViewModels/`)
  initialized with `any NetworkClientProtocol` for testability. Views render state and call ViewModel
  intents; they do not construct URLs or call services directly.
- **Domain APIs**: Focused structs in `AlphaLoopIOS/Services/` (`IOSBrokerAPI`, `IOSSignalAPI`,
  `IOSAlertAPI`, `IOSDeploymentAPI`, `IOSResearchAPI`, `IOSMarketAPI`, `IOSJournalAPI`) replace the
  retired monolithic `IOSMobileAPI`. Query values are built via `URLComponents` `percentEncodedQuery`
  so symbols like `BTC/USDT` are encoded once (`%2F`, never `%252F`).
- **Router**: Each tab is hosted in a `NavigationStack(path:)` owned by `IOSRootView`, pushing
  `IOSRoute` values (`.symbol`, `.signalDetail`, `.positionDetail`, `.strategyReplay`). There is
  **one root `.sheet(item:)`** presenting `IOSSheet` (`.profile`, `.follow`, `.alertEditor`,
  `.journalTag`) — no sheet-in-sheet. Pushed views never embed their own `NavigationStack`.
- **Deep links**: `IOSDeepLinkParser` handles `alphaloop://signal/<uuid>`, `alphaloop://symbol/<sym>`,
  `alphaloop://alerts`, `alphaloop://news`, `alphaloop://radar`, `alphaloop://follow?...`, and tab links.
  Links received before authentication are queued in `pendingDeepLinkURL` and consumed after login.
- **Loading & errors**: Single-flight loads, 20s polling scoped to the visible tab's `.task` lifecycle
  (cancelled on disappear / mode switch), `refresh=false` on background polls and `refresh=true` on
  pull-to-refresh. Errors never render as a fake empty state; cached data stays visible with a stale banner.
- **WebSocket**: `/ws?ticket=` subscribes to real backend channels (`signal_new`, `notifications`,
  `price_alert`, `risk_alert`, `risk`), increments domain revision counters, and ViewModels debounce
  (~0.9s) targeted reloads.
- **Network layer** (`AlphaLoop/Services/NetworkClient.swift`):
  - Bearer attached to all authenticated requests including `postForm` when a token exists.
  - FastAPI `detail` parsed into clean strings (`APIError.extractErrorMessage`, `userFacingMessage`).
  - `TokenRefreshCoordinator` coalesces concurrent 401 refreshes into one call; on refresh failure it
    clears Keychain tokens once and posts `.alphaLoopSessionExpired`, which signs the user out cleanly.

## Design Tokens, Price Color & L10n

- `IOSTheme` (colors + integer-point font tokens), `IOSSpacing`, `IOSRadius`, and shared components in
  `AlphaLoopIOS/DesignSystem/` (`PnLText`, `MetricTile`, `IOSBadge`/`ObsidianPill`, button styles,
  `IOSStatusBanner`, `IOSEmptyStateView`, `IOSSkeletonRows`). Matte cards via `.iosCard()`.
- **Price-color convention**: All PnL, price change %, equity deltas, and K-line up/down coloring use
  `env.gainColor(for:)` (respects `绿涨红跌` / `红涨绿跌`). Fixed semantic colors (`riskDanger`, `riskSafe`,
  `warning`) are reserved for risk/lock/health states and SL markers so they never invert.
- **Localization**: `SettingsState.language` persists to `UserDefaults` (`app.language`), debounces
  sync to `/auth/settings`, and `L10n` reads `UserDefaults` synchronously (thread-safe off main actor).
  iOS strings live in `L10n.IOS` (`AlphaLoop/Localization/L10n+IOS.swift`). `IOSRootView` applies
  `.id(settings.language)` so switching language in Profile re-renders the whole UI immediately.

## Shared Source Diet (`project.yml`)

`AlphaLoopIOS` compiles only the shared subset it actually uses from `AlphaLoop/`:
`Models/`, `Localization/`, `DesignSystem/DesignTokens.swift`, `State/{AppState,AuthState,SettingsState}.swift`,
and the specific `Services/` API clients listed in `project.yml`. macOS-only `ViewModels/` (including
WebKit canvas code) and unused services are **not** compiled into iOS. Do not add unguarded `AppKit`
imports to shared folders.

## Tests

- **Unit tests** (`AlphaLoopIOSTests`, hosted unit-test bundle, `@testable import AlphaLoopIOS`):
  API request/response contracts, deep link parser, market inference, bot mode filtering, position
  close/cancel & alert payloads, error/detail parsing, token refresh coalescing, and ViewModel state
  (success, partial failure, cached fallback). Uses `StubNetworkClient` (no live network).
- **UI tests** (`AlphaLoopIOSUITests`):
  - In CI (`macos-app` job), a real FastAPI backend runs on `127.0.0.1:8000` with a registered
    `ios@example.com` / `secret123` account; tests log in via `-autoLoginEmail` / `-autoLoginPassword`.
  - Preview workflow (`.github/workflows/ios-simulator-preview.yml`) runs
    `python3 scripts/ios_preview_mock_server.py 8000` (stateful mock for positions, orders, alerts,
    signals, and risk) and captures the `01_pulse` … `06_shield` screenshots.

```bash
cd macos-app
xcodegen generate --spec project.yml
xcodebuild test -project AlphaLoopIOS.xcodeproj -scheme AlphaLoopIOS \
  -destination "platform=iOS Simulator,id=<booted>" \
  -derivedDataPath .iosbuild CODE_SIGNING_ALLOWED=NO
```

Without an installed simulator runtime (SDK-only machine), verify compilation with `build` and
`xcodebuild ... build-for-testing -destination 'generic/platform=iOS Simulator'`.

## Automated OTA Signing, `itms-services://` Install & Bark Push

The workflow [`.github/workflows/build-ios-ipa.yml`](../.github/workflows/build-ios-ipa.yml)
automates end-to-end device delivery with zero Xcode on your local Mac:

1. Triggers automatically after `CI` succeeds on `main` (when `macos-app/`
   changes) or manually via **Run workflow** (`workflow_dispatch`).
2. Builds an `arm64` Release device binary pointing to `https://api.novspaceai.xyz`.
3. Signs it using your certificate & provisioning profile stored in GitHub
   **`production` Environment Secrets**:
   - `IOS_P12_BASE64` — Base64-encoded `.p12` certificate
   - `IOS_P12_PASSWORD` — `.p12` password
   - `IOS_PROVISION_PROFILE_BASE64` — Base64-encoded `.mobileprovision`
   - `BARK_URL` — your Bark push URL (e.g. `https://api.day.app/<key>`)
   (Helper script: `bash scripts/prepare-ios-ota-secrets.sh cert.p12 profile.mobileprovision`)
4. Automatically adapts `CFBundleIdentifier` & entitlements to match either
   explicit or wildcard provisioning profiles.
5. Publishes the signed `.ipa`, `manifest.plist`, `icon.png`, and an Obsidian
   1-tap **`install.html`** (`itms-services://?action=download-manifest&url=...`)
   to `https://api.novspaceai.xyz/ios-ota/`.
6. Pushes a Time-Sensitive **Bark** notification straight to your iPhone — tap
   it to open Safari and install in one tap.

When signing secrets are not set, the workflow falls back cleanly to uploading
an unsigned `arm64` `.ipa` artifact for manual sideloading.

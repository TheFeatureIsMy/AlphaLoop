# iOS App (AlphaLoopIOS — V3 Mobile-First Companion)

Designed as an away-from-desk **Command & Pulse Companion** (see
[2026-12-29-ios-native-companion-redesign-design.md](../docs/superpowers/specs/2026-12-29-ios-native-companion-redesign-design.md))
rather than a shrunken Web clone. Shared models, services, localization, and
state from `AlphaLoop/` are compiled directly into the iOS target (`iOS 17.0+`).

## Build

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
- Users can also hot-swap server endpoints on the Login screen or inside the
  Profile/Settings sheet without restarting the app.

## Current V3 Mobile Scope (4 Tabs + Profile Sheet)

1. **Pulse (`态势`)**: Mode-aware (`PAPER` / `DEMO` / `LIVE`) Hero Equity card
   with 7D sparkline, top active positions with SL/TP progress bars, running
   managed strategy deployment pills, offline snapshot cache indicator, and
   conditional risk alert banner.
2. **Signals (`情报`)**: Actionable Signal Queue (`+模拟跟踪`, `快捷下单`,
   archive), V5 AI Research Executive Briefs with native reader sheet, and
   Price/RSI/Drawdown Alert rules with inline toggles & quick-create sheet.
3. **Trade (`交易`)**: Mode-unified Positions, Pending Limit Orders (1-tap
   cancel), Managed Strategy Deployments (`pause`/`resume`/`stop` only), and
   a native **Quick Order Sheet** with an inline **R-Multiple Position Sizer**.
4. **Shield (`风控`)**: Persistent `Block New Entries` + fail-safe
   `Slide-to-Emergency-Stop` (`POST /api/v2/emergency/stop` + Face ID + haptic),
   Risk Guard utilization bars, and a compact Trading Journal (21-day PnL
   heatmap + recent settled trades + quick setup/mistake tagging).
5. **Profile & Settings Sheet**: Read-only tenant badge, live server switcher +
   `/health` probe, Face ID app/live-trade gates, language & price color
   convention (`绿涨红跌` / `红涨绿跌`), and Web Workbench handoff link.

Desktop-only authoring workflows (DAG Canvas, 90-day backtest grids, tenant
billing/member/audit administration) are intentionally excluded from iOS.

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

## UI Tests

`AlphaLoopIOSUITests` launches the app with DEBUG `-autoLoginEmail` /
`-autoLoginPassword` arguments and verifies `态势` → `情报` → `交易` → `风控`
plus the `设置` profile sheet:

```bash
xcodebuild test -project AlphaLoopIOS.xcodeproj -scheme AlphaLoopIOS \
  -destination "platform=iOS Simulator,id=<booted>" \
  -derivedDataPath .iosbuild CODE_SIGNING_ALLOWED=NO
```

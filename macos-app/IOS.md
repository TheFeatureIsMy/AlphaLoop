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

## Sideload / Third-Party Re-Signing (Unsigned Release IPA)

For installing on a real iPhone via third-party signing tools (e.g. ESign /
Feather / 万能签) without an Apple Developer signing account:

1. Run or download from the GitHub Actions workflow
   **`Build iOS Unsigned IPA (Sideload / Re-Sign)`**
   (`.github/workflows/build-ios-ipa.yml`).
2. Download the `AlphaLoop-iOS-Unsigned-IPA` artifact (`AlphaLoop-latest-unsigned.ipa`).
   It is a true `arm64` Release device binary with `APIBaseURL` pre-set to
   `https://api.novspaceai.xyz` and an opaque 1024px Obsidian AppIcon.
3. Import the `.ipa` into your signing tool, sign with your personal/enterprise
   certificate, and install on iPhone.
4. Notes for re-signed builds:
   - **Keychain session persistence** and **Face ID** work out of the box (no
     custom Keychain Access Group or special entitlements required).
   - **Real-time updates** run via 15-second active foreground refresh; alerts
     continue delivering via backend Telegram / WeCom / DingTalk / WxPusher
     channels without requiring an Apple APNs certificate.

## UI Tests

`AlphaLoopIOSUITests` launches the app with DEBUG `-autoLoginEmail` /
`-autoLoginPassword` arguments and verifies `态势` → `情报` → `交易` → `风控`
plus the `设置` profile sheet:

```bash
xcodebuild test -project AlphaLoopIOS.xcodeproj -scheme AlphaLoopIOS \
  -destination "platform=iOS Simulator,id=<booted>" \
  -derivedDataPath .iosbuild CODE_SIGNING_ALLOWED=NO
```

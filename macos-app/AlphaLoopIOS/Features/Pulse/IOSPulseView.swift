import SwiftUI

/// Tab 1: Cockpit Pulse — Apple Stocks / Robinhood Editorial Finance Grammar.
/// - Zero fake Bento boxes, zero duplicate TabBar shortcuts, zero neon-mint fog
/// - Frame-0 cached hydration so cold launch renders real telemetry immediately
/// - Split-decimal SF Pro hero balance + edge-to-edge interactive equity curve + hairline positions list
struct IOSPulseView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: PulseViewModel
    @State private var closeDialogTarget: IOSPositionTarget?
    @State private var cancelDialogTarget: IOSPositionTarget?
    @State private var shareImageURL: URL?
    @State private var hideAmounts = false

    init(env: IOSAppEnvironment) {
        self.env = env
        let model = PulseViewModel(env: env)
        // Frame-0 synchronous hydration from last known mode-scoped snapshot (eliminates cold-start spinner)
        if let snap = env.loadPulseSnapshot(for: env.accountMode) {
            model.cachedSnapshot = snap
            model.usingCachedData = true
        }
        _vm = State(initialValue: model)
    }

    private var dailyReturnPct: Double? {
        let base = vm.equity - vm.dailyPnl
        guard base > 1 else { return nil }
        return (vm.dailyPnl / base) * 100.0
    }

    private var showsRiskWord: Bool {
        if vm.isEmergencyLocked || vm.isManualBlocked { return true }
        switch vm.riskState.lowercased() {
        case "", "normal", "healthy", "ok", "safe":
            return false
        default:
            return true
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                banners

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                        .padding(.top, IOSSpacing.sm)
                } else {
                    heroEquitySection

                    if env.accountMode == .live && !vm.brokerAccounts.isEmpty {
                        brokerAccountsSection
                    }

                    openPositionsSection

                    if !vm.pendingTargets.isEmpty {
                        pendingOrdersSection
                    }

                    actionHubRows

                    IOSDailyDecisionCardView(env: env)
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.bottom, 120)
        }
        .background(IOSTheme.background)
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabPulse)
        .navigationBarTitleDisplayMode(.large)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                IOSChannelNavPill(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }
            }
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    IOSHaptics.lightTap()
                    hideAmounts.toggle()
                } label: {
                    Image(systemName: hideAmounts ? "eye.slash" : "eye")
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .accessibilityLabel(L10n.zh("隐藏金额", en: "Toggle privacy"))
                if let shareImageURL {
                    ShareLink(item: shareImageURL) {
                        Image(systemName: "square.and.arrow.up")
                            .font(.system(size: 15, weight: .medium))
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    .accessibilityLabel(L10n.IOS.share)
                }
                Button {
                    env.present(.profile)
                } label: {
                    Image(systemName: "person.crop.circle")
                        .font(.system(size: 18, weight: .medium))
                        .foregroundStyle(IOSTheme.text)
                }
                .accessibilityLabel(L10n.IOS.settings)
            }
        }
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.portfolioRevision) {
            vm.schedulePortfolioRefresh()
        }
        .onChange(of: env.realtimeSocket.riskRevision) {
            vm.scheduleRiskRefresh()
        }
        .onChange(of: env.realtimeSocket.signalRevision) {
            vm.schedulePortfolioRefresh()
        }
        // Passive Share Card + WidgetKit Snapshot + Automatic Dynamic Island Sync
        .task(id: "\(env.accountMode.rawValue)-\(vm.lastUpdatedAt?.timeIntervalSince1970 ?? 0)-\(env.autoLiveActivityEnabled)") {
            guard vm.hasLoadedOnce else { return }
            if vm.equity > 0 {
                shareImageURL = IOSPerformanceCardExporter.renderPNG(
                    modeLabel: env.accountMode.codeLabel,
                    equityText: IOSTheme.formatUSD(vm.equity),
                    pnlText: IOSTheme.formatUSD(vm.dailyPnl, signed: true),
                    pnlPositive: vm.dailyPnl >= 0,
                    openCount: vm.openTargets.count,
                    winRateText: winRateText,
                    pnlColor: env.gainColor(for: vm.dailyPnl)
                )
            }
            publishWidgetSnapshot()
            await syncPassiveLiveActivity()
        }
        .confirmationDialog(
            L10n.IOS.confirmCloseTitle,
            isPresented: Binding(
                get: { closeDialogTarget != nil },
                set: { if !$0 { closeDialogTarget = nil } }
            ),
            titleVisibility: .visible
        ) {
            if let target = closeDialogTarget {
                if target.kind == .paperOpen {
                    Button("\(L10n.IOS.closePositionShort) 100% · \(target.symbol)", role: .destructive) {
                        submitQuickClose(target: target, fraction: 1.0)
                    }
                } else {
                    ForEach([0.25, 0.5, 1.0], id: \.self) { fraction in
                        Button(quickCloseButtonTitle(target: target, fraction: fraction), role: .destructive) {
                            submitQuickClose(target: target, fraction: fraction)
                        }
                    }
                }
                Button(L10n.IOS.cancel, role: .cancel) {}
            }
        } message: {
            if let target = closeDialogTarget {
                Text(quickCloseMessage(target: target))
            }
        }
        .confirmationDialog(
            L10n.IOS.confirmCancelTitle,
            isPresented: Binding(
                get: { cancelDialogTarget != nil },
                set: { if !$0 { cancelDialogTarget = nil } }
            ),
            titleVisibility: .visible
        ) {
            if let target = cancelDialogTarget {
                Button("\(L10n.IOS.cancelOrderShort) · \(target.symbol)", role: .destructive) {
                    submitQuickCancel(target: target)
                }
                Button(L10n.IOS.cancel, role: .cancel) {}
            }
        } message: {
            if let target = cancelDialogTarget {
                let channel = target.isPaper ? L10n.IOS.modePaper : target.provider.uppercased()
                Text("\(target.symbol) · \(channel) · \(L10n.IOS.quantity) \(formatQty(target.qty))")
            }
        }
    }

    // MARK: - Passive WidgetKit + Dynamic Island Sync

    private func publishWidgetSnapshot() {
        guard !env.isUITestMockMode else { return }
        let top = vm.openTargets.max { abs($0.unrealizedPnl ?? 0) < abs($1.unrealizedPnl ?? 0) }
        IOSFrameZeroStore.publishWidgetSnapshot(
            IOSWidgetCockpitSnapshot(
                accountMode: env.accountMode.rawValue,
                equity: vm.equity,
                dailyPnl: vm.dailyPnl,
                unrealizedPnl: vm.unrealizedPnl,
                openPositions: vm.openTargets.count,
                runningBots: 0,
                totalBots: 0,
                riskState: vm.riskState,
                isLocked: vm.isEmergencyLocked || vm.isManualBlocked,
                topSymbol: top?.symbol ?? "",
                updatedAt: Date()
            )
        )
    }

    private func syncPassiveLiveActivity() async {
        guard !env.isUITestMockMode else { return }
        guard env.autoLiveActivityEnabled else {
            if env.liveActivityManager.isActive {
                await env.liveActivityManager.stopAll()
            }
            return
        }

        let shouldDisplay = !vm.openTargets.isEmpty || vm.isEmergencyLocked || vm.isManualBlocked
        if shouldDisplay {
            let top = vm.openTargets.max { abs($0.unrealizedPnl ?? 0) < abs($1.unrealizedPnl ?? 0) }
            let upnlPct = vm.equity > 0 ? (vm.unrealizedPnl / max(vm.equity - vm.unrealizedPnl, 1)) * 100 : 0
            await env.liveActivityManager.startOrUpdate(
                accountMode: env.accountMode.rawValue,
                equity: vm.equity,
                unrealizedPnl: vm.unrealizedPnl,
                unrealizedPnlPct: upnlPct,
                openPositions: vm.openTargets.count,
                topSymbol: top?.symbol ?? "—",
                topSymbolPnlPct: top?.unrealizedPnlPct ?? 0,
                riskState: vm.riskState,
                isLocked: vm.isEmergencyLocked || vm.isManualBlocked
            )
        } else if env.liveActivityManager.isActive {
            await env.liveActivityManager.stopAll()
        }
    }

    // MARK: - Top Priority Exception Banners (Invisible When Healthy)

    @ViewBuilder
    private var banners: some View {
        VStack(spacing: IOSSpacing.xs) {
            if vm.isEmergencyLocked || vm.isManualBlocked {
                IOSStatusBanner(
                    message: vm.isEmergencyLocked
                        ? L10n.IOS.emergencyLocked
                        : L10n.zh("手动暂停新开仓已生效（平仓/撤单仍可用）", en: "Manual entry pause active (close/cancel still available)"),
                    kind: vm.isEmergencyLocked ? .error : .warning
                )
            }

            if let loadError = vm.loadError, !vm.usingCachedData {
                IOSStatusBanner(
                    message: loadError,
                    kind: .error,
                    onRetry: { Task { await vm.refresh(force: true) } }
                )
            }

            ForEach(swrErrorKeys, id: \.self) { key in
                if let msg = vm.sectionErrors[key] {
                    IOSStatusBanner(
                        message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                        kind: .warning,
                        onRetry: { Task { await vm.refresh(force: true) } }
                    )
                }
            }

            if env.accountMode == .live && !vm.brokerErrors.isEmpty {
                IOSStatusBanner(
                    message: vm.brokerErrors.joined(separator: "\n"),
                    kind: .warning,
                    onRetry: { Task { await vm.refresh(force: true) } }
                )
            }

            if let actionError = vm.actionError, !actionError.isEmpty {
                IOSStatusBanner(
                    message: actionError,
                    kind: .error,
                    onDismiss: { vm.actionError = nil }
                )
            }
        }
        .padding(.bottom, (vm.isEmergencyLocked || vm.isManualBlocked || vm.loadError != nil || vm.actionError != nil) ? IOSSpacing.sm : 0)
    }

    private var swrErrorKeys: [String] {
        let accountKey = env.accountMode == .paper ? "account" : "brokerOverview"
        return vm.sectionErrors.keys.filter { key in
            if key == accountKey {
                if vm.usingCachedData { return false }
                if vm.loadError != nil { return false }
            }
            return true
        }.sorted()
    }

    // MARK: - Split-Decimal Hero Equity + Edge-to-Edge Interactive Equity Curve

    private var heroEquitySection: some View {
        let deltaColor = env.gainColor(for: vm.dailyPnl)

        return VStack(alignment: .leading, spacing: 0) {
            if hideAmounts {
                Text("$••••••")
                    .font(.system(size: 46, weight: .bold))
                    .tracking(-1.2)
                    .foregroundStyle(IOSTheme.text)
            } else {
                IOSSplitCurrencyText(value: vm.equity, integerSize: 46, decimalSize: 28)
            }

            HStack(spacing: 8) {
                if hideAmounts {
                    Text("•••")
                        .font(.system(size: 15, weight: .medium))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.textSecondary)
                } else {
                    Text(IOSTheme.formatUSD(vm.dailyPnl, signed: true))
                        .font(.system(size: 15, weight: .medium))
                        .monospacedDigit()
                        .foregroundStyle(deltaColor)
                    if let pct = dailyReturnPct {
                        Text(String(format: "%+.2f%%", pct))
                            .font(.system(size: 15, weight: .medium))
                            .monospacedDigit()
                            .foregroundStyle(deltaColor)
                    }
                }
                Text(L10n.zh("今日", en: "Today"))
                    .font(.system(size: 15))
                    .foregroundStyle(IOSTheme.textSecondary)
                if showsRiskWord {
                    Text(IOSTheme.localizedRiskState(vm.riskState))
                        .font(.system(size: 15))
                        .foregroundStyle(IOSTheme.riskDanger)
                }
                Spacer(minLength: 0)
            }
            .padding(.top, 4)

            if !vm.equityPoints.isEmpty {
                IOSInteractiveEquityChart(
                    points: vm.equityPoints,
                    usePaper: env.accountMode == .paper,
                    upColor: env.gainUpColor,
                    downColor: env.gainDownColor,
                    plotHeight: 236,
                    contentInset: IOSSpacing.md
                )
                .padding(.horizontal, -IOSSpacing.md)
                .padding(.top, 16)
            }

            bookFactLine
                .padding(.top, 16)
                .padding(.bottom, 20)
        }
    }

    private var bookFactLine: some View {
        let cash = hideAmounts ? "••••" : IOSTheme.formatCompactUSD(vm.cash)
        let unreal = hideAmounts ? "••••" : IOSTheme.formatUSD(vm.unrealizedPnl, signed: true)
        let unrealColor = hideAmounts ? IOSTheme.textSecondary : env.gainColor(for: vm.unrealizedPnl)
        return (
            Text("\(L10n.IOS.availableCash) \(cash)")
                .foregroundStyle(IOSTheme.textSecondary)
            + Text("  ·  \(L10n.IOS.unrealizedPnl) ")
                .foregroundStyle(IOSTheme.textSecondary)
            + Text(unreal)
                .foregroundStyle(unrealColor)
            + Text("  ·  \(L10n.IOS.winRate) \(winRateText)")
                .foregroundStyle(IOSTheme.textSecondary)
        )
        .font(.system(size: 13))
        .monospacedDigit()
        .lineLimit(2)
        .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - Broker Accounts (Live Mode)

    private var brokerAccountsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.IOS.brokerChannel)
                .padding(.top, 20)
                .padding(.bottom, 6)

            ForEach(Array(vm.brokerAccounts.enumerated()), id: \.element.id) { idx, account in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(account.provider)
                            .font(.system(size: 17, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Text("\(L10n.IOS.availableCash) \(hideAmounts ? "••••" : IOSTheme.formatCompactUSD(account.cash))")
                            .font(.system(size: 13))
                            .foregroundStyle(IOSTheme.textSecondary)
                            .monospacedDigit()
                    }
                    Spacer(minLength: 8)
                    Text(hideAmounts ? "••••" : IOSTheme.formatUSD(account.equity))
                        .font(.system(size: 16, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                }
                .padding(.vertical, 13)
                if idx < vm.brokerAccounts.count - 1 { IOSHairlineDivider() }
            }
        }
    }

    // MARK: - Active Positions (Apple Stocks Hairline List)

    private var openPositionsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                IOSSectionLabel(text: L10n.IOS.openPositions)
                Spacer()
                if vm.actionInFlight {
                    ProgressView().controlSize(.small)
                } else {
                    Text(L10n.zh("\(vm.openTargets.count) 笔", en: "\(vm.openTargets.count)"))
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }
            .padding(.top, 22)
            .padding(.bottom, 6)

            if vm.openTargets.isEmpty {
                if positionsLoadedCleanly && vm.hasLoadedOnce {
                    Text(L10n.zh("空仓", en: "Flat"))
                        .font(.system(size: 15))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .padding(.vertical, 16)
                }
            } else {
                ForEach(Array(vm.openTargets.enumerated()), id: \.element.id) { idx, target in
                    positionRow(target)
                    if idx < vm.openTargets.count - 1 {
                        IOSHairlineDivider()
                    }
                }
            }
        }
    }

    private func positionRow(_ target: IOSPositionTarget) -> some View {
        let pnl = target.unrealizedPnl ?? 0
        let pnlColor = env.gainColor(for: pnl)
        let price = target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—"

        return NavigationLink(value: IOSRoute.positionDetail(target)) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text(target.symbol)
                            .font(.system(size: 17, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        if let lev = target.leverage, lev > 1 {
                            Text(String(format: "%.0f×", lev))
                                .font(.system(size: 13, weight: .regular))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    Text("\(target.sideLabel) · \(formatQty(target.qty)) · \(price)")
                        .font(.system(size: 13))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .monospacedDigit()
                        .lineLimit(1)
                }

                Spacer(minLength: 8)

                VStack(alignment: .trailing, spacing: 2) {
                    if hideAmounts {
                        Text("••••")
                            .font(.system(size: 16, weight: .semibold))
                            .foregroundStyle(IOSTheme.textSecondary)
                    } else {
                        PnLText(value: pnl, color: pnlColor, font: .system(size: 16, weight: .semibold))
                    }
                    if let pct = target.unrealizedPnlPct {
                        Text(IOSTheme.formatPct(pct))
                            .font(.system(size: 13))
                            .monospacedDigit()
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }
            }
            .padding(.vertical, 13)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("position-link-\(target.id)")
        .contextMenu {
            Button {
                env.inspectSymbol(
                    target.symbol,
                    entryPrice: target.entryPrice,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit
                )
            } label: {
                Label(L10n.IOS.klineTitle, systemImage: "chart.xyaxis.line")
            }

            Button(role: .destructive) {
                closeDialogTarget = target
            } label: {
                Label(
                    target.kind == .paperOpen ? L10n.IOS.closePositionShort : L10n.IOS.reduce,
                    systemImage: "xmark.circle"
                )
            }
            .accessibilityIdentifier("quick-close-\(target.id)")
        }
        .disabled(vm.actionInFlight)
        .background {
            Text(target.kind == .paperOpen ? L10n.IOS.closePositionShort : L10n.IOS.reduce)
                .font(.system(size: 1))
                .foregroundStyle(Color.clear)
                .frame(width: 1, height: 1)
                .allowsHitTesting(false)
                .accessibilityIdentifier("quick-close-\(target.id)")
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { closeDialogTarget = target }
        }
    }

    // MARK: - Pending Orders

    private var pendingOrdersSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                IOSSectionLabel(text: L10n.IOS.pendingOrders)
                Spacer()
                Text(L10n.zh("\(vm.pendingTargets.count) 笔", en: "\(vm.pendingTargets.count)"))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            .padding(.top, 22)
            .padding(.bottom, 6)

            ForEach(Array(vm.pendingTargets.enumerated()), id: \.element.id) { idx, target in
                HStack(spacing: 11) {
                    NavigationLink(value: IOSRoute.positionDetail(target)) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(target.symbol)
                                .font(.system(size: 17, weight: .semibold))
                                .foregroundStyle(IOSTheme.text)
                            HStack(spacing: 4) {
                                Text(target.sideLabel)
                                Text("· \(formatQty(target.qty)) @ \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                            }
                            .font(.system(size: 13))
                            .foregroundStyle(IOSTheme.textSecondary)
                            .monospacedDigit()
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("pending-link-\(target.id)")

                    Button {
                        cancelDialogTarget = target
                    } label: {
                        Text(L10n.IOS.cancelOrderShort)
                            .font(.system(size: 15, weight: .regular))
                            .foregroundStyle(IOSTheme.riskDanger)
                    }
                    .buttonStyle(.plain)
                    .disabled(vm.actionInFlight)
                    .accessibilityIdentifier("quick-cancel-\(target.id)")
                }
                .padding(.vertical, 12)
                if idx < vm.pendingTargets.count - 1 { IOSHairlineDivider() }
            }
        }
    }

    // MARK: - Clean Apple Grouped Action Hub (Signals & Price Alerts — Zero Extra Tab Clutter)

    private var actionHubRows: some View {
        VStack(spacing: 0) {
            Button {
                IOSHaptics.selection()
                env.openOpportunities(segment: .signals)
            } label: {
                HStack {
                    Text(L10n.zh("信号", en: "Signals"))
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    if env.unreadSignalsCount > 0 {
                        Text("\(env.unreadSignalsCount)")
                            .font(.system(size: 15, weight: .regular))
                            .monospacedDigit()
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.vertical, 14)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("open-opportunities-row")

            IOSHairlineDivider()

            Button {
                IOSHaptics.selection()
                env.openOpportunities(segment: .alerts)
            } label: {
                HStack {
                    Text(L10n.zh("提醒", en: "Alerts"))
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.vertical, 14)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("open-alerts-row")
        }
        .padding(.top, 18)
        .overlay(alignment: .top) { IOSHairlineDivider() }
    }

    // MARK: - Helpers

    private var positionsLoadedCleanly: Bool {
        if vm.sectionErrors["positions"] != nil { return false }
        if env.accountMode == .live && vm.sectionErrors["brokerOverview"] != nil { return false }
        if env.accountMode == .paper && vm.sectionErrors["account"] != nil && !vm.usingCachedData { return false }
        return true
    }

    private var winRateText: String {
        if env.accountMode == .paper, let pct = vm.paperAccount?.winRatePct {
            return String(format: "%.1f%%", pct)
        }
        if let summary = vm.journalOverview?.summary {
            return String(format: "%.1f%%", summary.winRatePct)
        }
        return "—"
    }

    private func quickCloseButtonTitle(target: IOSPositionTarget, fraction: Double) -> String {
        let pct = Int((fraction * 100).rounded())
        let base = fraction >= 0.999 ? "\(L10n.IOS.closePositionShort) \(pct)%" : "\(L10n.IOS.reduce) \(pct)%"
        return target.isPaper ? base : "\(base) · LIVE"
    }

    private func quickCloseMessage(target: IOSPositionTarget) -> String {
        let channel = target.isPaper ? L10n.IOS.modePaper : target.provider.uppercased()
        return "\(target.symbol) · \(channel) · \(L10n.IOS.quantity) \(formatQty(target.qty))"
    }

    private func submitQuickClose(target: IOSPositionTarget, fraction: Double) {
        guard !vm.actionInFlight else { return }
        let requiresBiometric = PositionDetailViewModel.requiresBiometric(
            target: target,
            accountMode: env.accountMode,
            biometricLiveGate: env.biometricLiveGate
        )
        Task {
            let ok = await vm.closePosition(
                target: target,
                fraction: fraction,
                requiresBiometric: requiresBiometric,
                biometricGate: { reason in await env.biometricAuthenticate(reason: reason) }
            )
            if ok {
                IOSHaptics.orderSuccess()
                env.portfolioRevision += 1
                env.showToast(fraction >= 0.999 ? L10n.IOS.closedSuccess : L10n.IOS.reduceSuccess)
            } else {
                IOSHaptics.warning()
            }
        }
    }

    private func submitQuickCancel(target: IOSPositionTarget) {
        guard !vm.actionInFlight else { return }
        let requiresBiometric = PositionDetailViewModel.requiresBiometric(
            target: target,
            accountMode: env.accountMode,
            biometricLiveGate: env.biometricLiveGate
        )
        Task {
            let ok = await vm.cancelOrder(
                target: target,
                requiresBiometric: requiresBiometric,
                biometricGate: { reason in await env.biometricAuthenticate(reason: reason) }
            )
            if ok {
                IOSHaptics.orderSuccess()
                env.portfolioRevision += 1
                env.showToast(L10n.IOS.cancelledSuccess)
            } else {
                IOSHaptics.warning()
            }
        }
    }

    private func formatQty(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.0f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.4f", value)
    }
}

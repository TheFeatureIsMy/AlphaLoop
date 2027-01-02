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

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                banners

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                        .padding(.top, IOSSpacing.sm)
                } else {
                    heroEquitySection
                    kpiTypographicStrip

                    if env.accountMode == .live && !vm.brokerAccounts.isEmpty {
                        brokerAccountsSection
                    }

                    openPositionsSection

                    if !vm.pendingTargets.isEmpty {
                        pendingOrdersSection
                    }

                    actionHubRows
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.bottom, 36)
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

        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if hideAmounts {
                    Text("$••••••")
                        .font(.system(size: 38, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                } else {
                    IOSSplitCurrencyText(value: vm.equity)
                }
                Spacer(minLength: 4)
                Button {
                    IOSHaptics.lightTap()
                    hideAmounts.toggle()
                } label: {
                    Image(systemName: hideAmounts ? "eye.slash" : "eye")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                        .frame(width: 32, height: 32)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(L10n.zh("隐藏金额", en: "Toggle privacy"))
            }

            HStack(spacing: 6) {
                if hideAmounts {
                    Text("•••")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(IOSTheme.textSecondary)
                } else {
                    let arrow = vm.dailyPnl > 0 ? "▲" : (vm.dailyPnl < 0 ? "▼" : "")
                    let pctText = dailyReturnPct.map { String(format: " (%+.2f%%)", $0) } ?? ""
                    Text("\(arrow) \(IOSTheme.formatUSD(vm.dailyPnl, signed: true))\(pctText)")
                        .font(.system(size: 14, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(deltaColor)
                }
                Text(L10n.zh("今日", en: "Today"))
                    .font(.system(size: 14))
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text(IOSTheme.localizedRiskState(vm.riskState))
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle((vm.isEmergencyLocked || vm.isManualBlocked) ? IOSTheme.riskDanger : IOSTheme.textMuted)
            }

            if !vm.equityPoints.isEmpty {
                IOSInteractiveEquityChart(
                    points: vm.equityPoints,
                    usePaper: env.accountMode == .paper,
                    upColor: env.gainUpColor,
                    downColor: env.gainDownColor
                )
                .padding(.top, 12)
            }
        }
        .padding(.bottom, 14)
        .overlay(alignment: .bottom) { IOSHairlineDivider() }
    }

    // MARK: - Clean 3-Column Typographic KPI Strip (Zero Boxes, Zero Filler)

    private var kpiTypographicStrip: some View {
        HStack(spacing: 0) {
            kpiCell(
                label: L10n.IOS.availableCash,
                value: hideAmounts ? "••••" : IOSTheme.formatCompactUSD(vm.cash),
                color: IOSTheme.text
            )
            Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 32)
            kpiCell(
                label: L10n.IOS.unrealizedPnl,
                value: hideAmounts ? "••••" : IOSTheme.formatUSD(vm.unrealizedPnl, signed: true),
                color: hideAmounts ? IOSTheme.textSecondary : env.gainColor(for: vm.unrealizedPnl),
                leadingPad: 12
            )
            Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 32)
            kpiCell(
                label: L10n.IOS.winRate,
                value: winRateText,
                color: IOSTheme.text,
                leadingPad: 12
            )
        }
        .padding(.vertical, 14)
        .overlay(alignment: .bottom) { IOSHairlineDivider() }
    }

    private func kpiCell(label: String, value: String, color: Color, leadingPad: CGFloat = 0) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(IOSTheme.textSecondary)
            Text(value)
                .font(.system(size: 15, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(color)
                .lineLimit(1)
                .minimumScaleFactor(0.78)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, leadingPad)
    }

    // MARK: - Broker Accounts (Live Mode)

    private var brokerAccountsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.IOS.brokerChannel)
                .padding(.top, 20)
                .padding(.bottom, 6)

            ForEach(Array(vm.brokerAccounts.enumerated()), id: \.element.id) { idx, account in
                HStack(spacing: IOSSpacing.sm) {
                    IOSAssetGlyph(symbol: account.provider, size: 34)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(account.provider.uppercased())
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        Text("\(account.mode.uppercased()) · \(L10n.IOS.availableCash) \(hideAmounts ? "••••" : IOSTheme.formatCompactUSD(account.cash))")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    Text(hideAmounts ? "••••" : IOSTheme.formatUSD(account.equity))
                        .font(IOSTheme.monoMetric)
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                }
                .padding(.vertical, 12)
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
                    IOSEmptyStateView(
                        title: L10n.zh("当前空仓", en: "No Open Positions"),
                        message: L10n.zh("策略引擎正在后台巡航，信号触发后自动入场。", en: "Strategies are patrolling in the background."),
                        systemImage: "waveform.path.ecg"
                    )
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
        let sideColor = target.isShort ? env.gainDownColor : env.gainUpColor
        let pnl = target.unrealizedPnl ?? 0
        let pnlColor = env.gainColor(for: pnl)

        return VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 11) {
                NavigationLink(value: IOSRoute.positionDetail(target)) {
                    HStack(spacing: 11) {
                        IOSAssetGlyph(symbol: target.symbol, size: 36)

                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 5) {
                                Text(target.symbol)
                                    .font(.system(size: 16, weight: .semibold))
                                    .foregroundStyle(IOSTheme.text)
                                if let lev = target.leverage, lev > 1 {
                                    Text(String(format: "%.0f×", lev))
                                        .font(.system(size: 11, weight: .medium))
                                        .foregroundStyle(IOSTheme.textSecondary)
                                }
                            }
                            HStack(spacing: 4) {
                                Text(target.sideLabel)
                                    .foregroundStyle(sideColor)
                                Text("· \(formatQty(target.qty)) · \(L10n.zh("均价", en: "@")) \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                            .font(.system(size: 12))
                            .monospacedDigit()
                            .lineLimit(1)
                        }

                        Spacer(minLength: 4)

                        VStack(alignment: .trailing, spacing: 2) {
                            if hideAmounts {
                                Text("••••")
                                    .font(IOSTheme.monoMetric)
                                    .foregroundStyle(IOSTheme.textSecondary)
                            } else {
                                PnLText(value: pnl, color: pnlColor, font: .system(size: 16, weight: .semibold))
                            }
                            if let pct = target.unrealizedPnlPct {
                                Text(IOSTheme.formatPct(pct))
                                    .font(.system(size: 12, weight: .medium))
                                    .monospacedDigit()
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("position-link-\(target.id)")

                Menu {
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
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                        .frame(width: 26, height: 34)
                        .contentShape(Rectangle())
                }
                .disabled(vm.actionInFlight)
                .accessibilityIdentifier("quick-close-\(target.id)")
            }

            if let entry = target.entryPrice, (target.stopLoss != nil || target.takeProfit != nil) {
                IOSCompactPositionProgressBar(
                    entry: entry,
                    current: target.currentPrice ?? entry,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit,
                    side: target.isShort ? "short" : "long",
                    upColor: env.gainUpColor
                )
            }
        }
        .padding(.vertical, 13)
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
                        HStack(spacing: 11) {
                            IOSAssetGlyph(symbol: target.symbol, size: 34)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(target.symbol)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.text)
                                HStack(spacing: 4) {
                                    Text(target.sideLabel)
                                        .foregroundStyle(target.isShort ? env.gainDownColor : env.gainUpColor)
                                    Text("· \(formatQty(target.qty)) @ \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                        .foregroundStyle(IOSTheme.textSecondary)
                                }
                                .font(.system(size: 12))
                                .monospacedDigit()
                            }
                            Spacer()
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("pending-link-\(target.id)")

                    Button {
                        cancelDialogTarget = target
                    } label: {
                        Text(L10n.IOS.cancelOrderShort)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(IOSTheme.riskDanger)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(IOSTheme.riskDanger.opacity(0.12), in: Capsule())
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
                    Text(L10n.zh("AI 信号与市场机会", en: "AI Signals & Opportunities"))
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    if env.unreadSignalsCount > 0 {
                        Text("\(env.unreadSignalsCount)")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(IOSTheme.primaryActionFg)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(IOSTheme.primaryActionBg, in: Capsule())
                    }
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.vertical, 14)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("open-opportunities-row")

            IOSHairlineDivider().padding(.leading, IOSSpacing.md)

            Button {
                IOSHaptics.selection()
                env.openOpportunities(segment: .alerts)
            } label: {
                HStack {
                    Text(L10n.zh("价格与条件提醒", en: "Price & Condition Alerts"))
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.vertical, 14)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("open-alerts-row")
        }
        .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        .padding(.top, 22)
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

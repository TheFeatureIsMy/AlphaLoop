import SwiftUI

struct IOSPulseView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: PulseViewModel
    @State private var closeDialogTarget: IOSPositionTarget?
    @State private var cancelDialogTarget: IOSPositionTarget?
    @State private var shareImageURL: URL?
    @State private var hideAmounts = false

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: PulseViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                banners

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                } else {
                    heroEquitySection
                    bentoWidgetGrid

                    if env.accountMode == .live && !vm.brokerAccounts.isEmpty {
                        brokerAccountsSection
                    }

                    openPositionsSection

                    if !vm.pendingTargets.isEmpty {
                        pendingOrdersSection
                    }
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.xs)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabPulse)
        .navigationBarTitleDisplayMode(.inline)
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
                        .foregroundStyle(env.accountMode.accentColor)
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
        // Passive Share Card + Automatic Passive Dynamic Island Sync (zero manual button!)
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

    // MARK: - Passive Automatic Dynamic Island Sync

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

    // MARK: - Banners

    @ViewBuilder
    private var banners: some View {
        if vm.usingCachedData, let snap = vm.cachedSnapshot {
            IOSStatusBanner(
                message: "\(L10n.IOS.offlineCachePrefix) · \(Self.timeFormatter.string(from: snap.savedAt)) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }

        if vm.isEmergencyLocked || vm.isManualBlocked {
            IOSStatusBanner(
                message: vm.isEmergencyLocked
                    ? L10n.IOS.emergencyLocked
                    : L10n.zh("手动禁止新开仓已生效（平仓/撤单仍可用）", en: "Manual entry block active (close/cancel still available)"),
                kind: vm.isEmergencyLocked ? .error : .warning,
                onRetry: nil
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

    // MARK: - Apple Stocks Style Borderless Hero Equity

    private var heroEquitySection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(spacing: IOSSpacing.xs) {
                Text(env.accountMode == .paper ? L10n.IOS.paperAccount : L10n.IOS.liveAccount)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)

                Button {
                    IOSHaptics.lightTap()
                    hideAmounts.toggle()
                } label: {
                    Image(systemName: hideAmounts ? "eye.slash" : "eye")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(L10n.zh("隐藏金额", en: "Toggle privacy"))

                Spacer()

                HStack(spacing: 5) {
                    Circle()
                        .fill((vm.isEmergencyLocked || vm.isManualBlocked) ? IOSTheme.riskDanger : IOSTheme.riskSafe)
                        .frame(width: 6, height: 6)
                    Text(IOSTheme.localizedRiskState(vm.riskState))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            Text(hideAmounts ? "****.**" : IOSTheme.formatUSD(vm.equity))
                .font(IOSTheme.heroNumber)
                .monospacedDigit()
                .contentTransition(.numericText(value: vm.equity))
                .foregroundStyle(IOSTheme.text)

            HStack(spacing: IOSSpacing.sm) {
                HStack(spacing: 6) {
                    Text(L10n.IOS.dailyPnl)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                    if hideAmounts {
                        Text("***")
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.textSecondary)
                    } else {
                        PnLText(
                            value: vm.dailyPnl,
                            color: env.gainColor(for: vm.dailyPnl),
                            font: IOSTheme.mono
                        )
                        .padding(.horizontal, IOSSpacing.xs)
                        .padding(.vertical, 3)
                        .background(
                            env.gainColor(for: vm.dailyPnl).opacity(0.14),
                            in: Capsule()
                        )
                    }
                }

                Spacer()

                HStack(spacing: 4) {
                    Text(L10n.IOS.unrealizedPnl)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    if hideAmounts {
                        Text("***")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    } else {
                        PnLText(
                            value: vm.unrealizedPnl,
                            color: env.gainColor(for: vm.unrealizedPnl),
                            font: IOSTheme.mono
                        )
                    }
                }
            }

            if !vm.equityPoints.isEmpty {
                IOSInteractiveEquityChart(
                    points: vm.equityPoints,
                    usePaper: env.accountMode == .paper,
                    accentColor: env.gainColor(for: vm.dailyPnl),
                    upColor: env.gainUpColor,
                    downColor: env.gainDownColor
                )
                .padding(.top, IOSSpacing.xs)
            }
        }
        .padding(.vertical, IOSSpacing.xxs)
    }

    // MARK: - Apple Wallet / Stocks 2x2 Bento Card Flow

    private var bentoWidgetGrid: some View {
        let sparkValues = vm.equityPoints.suffix(10).map { env.accountMode == .paper ? $0.paperEquityUsd : $0.totalEquityUsd }
        let isRiskBlocked = vm.isEmergencyLocked || vm.isManualBlocked

        return LazyVGrid(
            columns: [
                GridItem(.flexible(), spacing: IOSSpacing.sm),
                GridItem(.flexible(), spacing: IOSSpacing.sm),
            ],
            spacing: IOSSpacing.sm
        ) {
            // Bento 1: Available Cash & Margin
            IOSBentoTile(
                icon: "banknote",
                iconColor: env.accountMode.accentColor,
                title: L10n.IOS.availableCash
            ) {
                Text(hideAmounts ? "****" : IOSTheme.formatUSD(vm.cash))
                    .font(.system(size: 17, weight: .bold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)
                Text(env.accountMode == .paper ? L10n.zh("统一模拟账本", en: "Paper Ledger") : L10n.zh("外部券商保证金", en: "Broker Margin"))
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(IOSTheme.textMuted)
            }

            // Bento 2: Win Rate + Micro Sparkline
            IOSBentoTile(
                icon: "chart.line.uptrend.xyaxis",
                iconColor: env.gainColor(for: vm.dailyPnl),
                title: L10n.IOS.winRate
            ) {
                HStack(alignment: .bottom, spacing: IOSSpacing.xs) {
                    Text(winRateText)
                        .font(.system(size: 17, weight: .bold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                    Spacer(minLength: 4)
                    if sparkValues.count >= 2 {
                        IOSMicroSparkline(values: sparkValues, color: env.gainColor(for: vm.dailyPnl), height: 22)
                            .frame(width: 56)
                    }
                }
                Text(L10n.zh("历史已结胜率", en: "Closed Win Rate"))
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(IOSTheme.textMuted)
            }

            // Bento 3: Strategy Automation Entry (Tap -> Strategies)
            Button {
                IOSHaptics.selection()
                env.selectedTab = .strategies
            } label: {
                IOSBentoTile(
                    icon: "cpu",
                    iconColor: IOSTheme.info,
                    title: L10n.IOS.tabStrategies,
                    trailing: "›"
                ) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(IOSTheme.riskSafe)
                            .frame(width: 6, height: 6)
                        Text(L10n.zh("巡航监控中", en: "Auto Patrol"))
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                    }
                    Text(L10n.zh("点击查看引擎状态", en: "Inspect running bots"))
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
            .buttonStyle(.iosCardPress)

            // Bento 4: Risk Firewall Shield (Tap -> Shield)
            Button {
                IOSHaptics.selection()
                env.selectedTab = .shield
            } label: {
                IOSBentoTile(
                    icon: "shield.lefthalf.filled",
                    iconColor: isRiskBlocked ? IOSTheme.riskDanger : IOSTheme.riskSafe,
                    title: L10n.IOS.tabShield,
                    trailing: "›"
                ) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(isRiskBlocked ? IOSTheme.riskDanger : IOSTheme.riskSafe)
                            .frame(width: 6, height: 6)
                        Text(isRiskBlocked ? L10n.zh("防御已锁定", en: "Locked") : L10n.zh("门禁正常", en: "Healthy"))
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(isRiskBlocked ? IOSTheme.riskDanger : IOSTheme.text)
                    }
                    Text(L10n.zh("风控与 21 日复盘", en: "Guards & Journal"))
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
            .buttonStyle(.iosCardPress)
        }
    }

    // MARK: - Broker Accounts (Live Mode)

    private var brokerAccountsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: L10n.IOS.brokerChannel)
            ForEach(vm.brokerAccounts) { account in
                HStack(spacing: IOSSpacing.sm) {
                    IOSAssetGlyph(symbol: account.provider, size: 34)
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(account.provider.uppercased())
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.text)
                            IOSBadge(
                                text: account.mode.uppercased(),
                                color: account.mode.lowercased() == "live" ? IOSTheme.riskSafe : IOSTheme.info
                            )
                        }
                        Text("\(L10n.IOS.availableCash) \(hideAmounts ? "****" : IOSTheme.formatUSD(account.cash))")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    Spacer()
                    Text(hideAmounts ? "****" : IOSTheme.formatUSD(account.equity))
                        .font(IOSTheme.monoMetric)
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                }
                .iosCard(padding: IOSSpacing.sm)
            }
        }
    }

    // MARK: - Open Positions (Wallet Card Style + Inline SL/TP Track + Restrained Action Menu)

    private var openPositionsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.openPositions)
                Text("(\(vm.openTargets.count))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
                Spacer()
                if vm.actionInFlight {
                    ProgressView().controlSize(.small).tint(env.accountMode.accentColor)
                }
            }

            if vm.openTargets.isEmpty {
                if positionsLoadedCleanly && vm.hasLoadedOnce {
                    IOSEmptyStateView(
                        title: L10n.zh("当前空仓", en: "No Open Positions"),
                        message: L10n.zh("策略引擎正在后台巡航，信号触发后自动入场。", en: "Bots are patrolling in the background."),
                        systemImage: "tray"
                    )
                    .iosCard()
                }
            } else {
                ForEach(vm.openTargets) { target in
                    positionCard(target)
                }
            }
        }
    }

    private func positionCard(_ target: IOSPositionTarget) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(alignment: .top, spacing: IOSSpacing.sm) {
                NavigationLink(value: IOSRoute.positionDetail(target)) {
                    HStack(spacing: IOSSpacing.sm) {
                        IOSAssetGlyph(symbol: target.symbol, size: 38)

                        VStack(alignment: .leading, spacing: 3) {
                            HStack(spacing: 6) {
                                Text(target.symbol)
                                    .font(IOSTheme.cardTitle)
                                    .foregroundStyle(IOSTheme.text)
                                IOSBadge(
                                    text: target.sideLabel,
                                    color: target.isShort ? env.gainDownColor : env.gainUpColor
                                )
                                if let lev = target.leverage, lev > 1 {
                                    Text(String(format: "%.0fx", lev))
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.textSecondary)
                                        .padding(.horizontal, 5)
                                        .padding(.vertical, 2)
                                        .background(Color.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                                }
                            }
                            Text("\(formatQty(target.qty)) @ \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                .font(IOSTheme.monoLabel)
                                .monospacedDigit()
                                .foregroundStyle(IOSTheme.textMuted)
                        }

                        Spacer(minLength: 4)

                        VStack(alignment: .trailing, spacing: 3) {
                            if hideAmounts {
                                Text("****")
                                    .font(IOSTheme.monoMetric)
                                    .foregroundStyle(IOSTheme.textSecondary)
                            } else {
                                PnLText(
                                    value: target.unrealizedPnl ?? 0,
                                    color: env.gainColor(for: target.unrealizedPnl ?? 0),
                                    font: IOSTheme.monoMetric
                                )
                            }
                            if let pct = target.unrealizedPnlPct {
                                PnLText(
                                    value: pct,
                                    color: env.gainColor(for: pct),
                                    format: .percent,
                                    font: IOSTheme.monoLabel
                                )
                            }
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("position-link-\(target.id)")

                // Restrained native action menu (replaces bulky grey/red bottom button row!)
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
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(width: 28, height: 36)
                        .contentShape(Rectangle())
                }
                .disabled(vm.actionInFlight)
                .accessibilityIdentifier("quick-close-\(target.id)")
            }

            if (target.stopLoss != nil || target.takeProfit != nil), let entry = target.entryPrice {
                IOSSLTPProgressBar(
                    entry: entry,
                    current: target.currentPrice ?? entry,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit,
                    side: target.isShort ? "short" : "long",
                    upColor: env.gainUpColor
                )
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    // MARK: - Pending Orders (Compact Wallet Rows)

    private var pendingOrdersSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.pendingOrders)
                Text("(\(vm.pendingTargets.count))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
                Spacer()
            }

            VStack(spacing: 0) {
                ForEach(vm.pendingTargets) { target in
                    HStack(spacing: IOSSpacing.sm) {
                        NavigationLink(value: IOSRoute.positionDetail(target)) {
                            HStack(spacing: IOSSpacing.sm) {
                                IOSAssetGlyph(symbol: target.symbol, size: 32)
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 5) {
                                        Text(target.symbol)
                                            .font(IOSTheme.bodyStrong)
                                            .foregroundStyle(IOSTheme.text)
                                        IOSBadge(
                                            text: target.sideLabel,
                                            color: target.isShort ? env.gainDownColor : env.gainUpColor
                                        )
                                    }
                                    Text("\(formatQty(target.qty)) @ \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.textMuted)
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
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.riskDanger)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 6)
                                .background(IOSTheme.riskDanger.opacity(0.12), in: Capsule())
                        }
                        .buttonStyle(.plain)
                        .disabled(vm.actionInFlight)
                        .accessibilityIdentifier("quick-cancel-\(target.id)")
                    }
                    .padding(.vertical, IOSSpacing.xs)

                    if target.id != vm.pendingTargets.last?.id {
                        IOSHairlineDivider()
                    }
                }
            }
            .iosCard(padding: IOSSpacing.sm)
        }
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
        return String(format: "%.6f", value)
    }

    private static let timeFormatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f
    }()
}

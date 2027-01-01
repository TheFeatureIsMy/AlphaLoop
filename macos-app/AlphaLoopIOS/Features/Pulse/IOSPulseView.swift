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
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                IOSAccountModeStrip(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }

                banners

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                } else {
                    heroEquitySection
                    systemPulseStrip

                    if env.accountMode == .live && !vm.brokerAccounts.isEmpty {
                        brokerAccountsSection
                    }

                    openPositionsSection
                    pendingOrdersSection
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabPulse)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    env.present(.profile)
                } label: {
                    Image(systemName: "gearshape")
                        .font(IOSTheme.cardTitle)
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
        .task(id: "\(env.accountMode.rawValue)-\(vm.lastUpdatedAt?.timeIntervalSince1970 ?? 0)") {
            guard vm.hasLoadedOnce, vm.equity > 0 else { return }
            let winRateText = winRateText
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

    /// Flat borderless institutional hero equity + inline equity curve (no boxed card clutter).
    private var heroEquitySection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.xs) {
                Text(env.accountMode == .paper ? L10n.IOS.paperAccount : L10n.IOS.liveAccount)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)

                Button {
                    IOSHaptics.lightTap()
                    hideAmounts.toggle()
                } label: {
                    Image(systemName: hideAmounts ? "eye.slash" : "eye")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(L10n.zh("隐藏金额", en: "Toggle privacy"))

                Spacer()

                IOSBadge(
                    text: vm.riskState.uppercased(),
                    color: (vm.isEmergencyLocked || vm.isManualBlocked) ? IOSTheme.riskDanger : IOSTheme.riskSafe
                )
            }

            Text(hideAmounts ? "****.**" : IOSTheme.formatUSD(vm.equity))
                .font(IOSTheme.heroNumber)
                .monospacedDigit()
                .foregroundStyle(IOSTheme.text)

            HStack(spacing: IOSSpacing.sm) {
                HStack(spacing: IOSSpacing.xxs) {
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
                            in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        )
                    }
                }

                Spacer()

                HStack(spacing: IOSSpacing.xxs) {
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
                .padding(.top, IOSSpacing.xxs)
            }
        }
        .padding(.vertical, IOSSpacing.xs)
    }

    /// 3-column quant system pulse bar + compact Share / Dynamic Island actions.
    private var systemPulseStrip: some View {
        VStack(spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.sm) {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.availableCash)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    Text(hideAmounts ? "****" : IOSTheme.formatUSD(vm.cash))
                        .font(IOSTheme.mono)
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.winRate)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    Text(winRateText)
                        .font(IOSTheme.mono)
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                VStack(alignment: .trailing, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.openPositions)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    HStack(spacing: 5) {
                        Circle()
                            .fill(vm.openTargets.isEmpty ? IOSTheme.textMuted : env.accountMode.accentColor)
                            .frame(width: 6, height: 6)
                        Text("\(vm.openTargets.count)")
                            .font(IOSTheme.mono)
                            .monospacedDigit()
                            .foregroundStyle(IOSTheme.text)
                    }
                }
            }

            IOSHairlineDivider()

            HStack(spacing: IOSSpacing.xs) {
                if let shareImageURL {
                    ShareLink(item: shareImageURL) {
                        Label(L10n.IOS.share, systemImage: "square.and.arrow.up")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.text)
                            .padding(.horizontal, IOSSpacing.sm)
                            .frame(minHeight: 36)
                            .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                    .stroke(IOSTheme.hairline, lineWidth: 0.5)
                            )
                    }
                }

                Button {
                    toggleLiveActivity()
                } label: {
                    HStack(spacing: IOSSpacing.xxs) {
                        Image(systemName: env.liveActivityManager.isActive ? "stop.circle" : "waveform.badge.magnifyingglass")
                        Text(env.liveActivityManager.isActive ? L10n.IOS.stopBot : L10n.IOS.liveActivity)
                            .font(IOSTheme.captionText)
                            .lineLimit(1)
                    }
                    .foregroundStyle(env.liveActivityManager.isActive ? IOSTheme.warning : env.accountMode.accentColor)
                    .frame(maxWidth: .infinity, minHeight: 36)
                    .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                            .stroke(IOSTheme.hairline, lineWidth: 0.5)
                    )
                }
                .buttonStyle(.plain)
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    private var brokerAccountsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.brokerChannel)
            ForEach(vm.brokerAccounts) { account in
                VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                    HStack {
                        Text(account.provider.uppercased())
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(
                            text: account.mode.uppercased(),
                            color: account.mode.lowercased() == "live" ? IOSTheme.riskSafe : IOSTheme.info
                        )
                        if let status = account.status, !status.isEmpty {
                            IOSBadge(text: status.uppercased(), color: IOSTheme.warning)
                        }
                        Spacer()
                    }
                    HStack {
                        Text("\(L10n.IOS.accountEquity) \(IOSTheme.formatUSD(account.equity))")
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        Text("\(L10n.IOS.availableCash) \(IOSTheme.formatUSD(account.cash))")
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }
                .iosCard()
            }
        }
    }

    private var openPositionsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.openPositions)
                Spacer()
                if vm.actionInFlight {
                    ProgressView().tint(IOSTheme.accent)
                }
                Text("\(vm.openTargets.count)")
                    .font(IOSTheme.mono)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            if vm.openTargets.isEmpty {
                if positionsLoadedCleanly && vm.hasLoadedOnce {
                    IOSEmptyStateView(
                        title: L10n.zh("当前无持仓", en: "No Open Positions"),
                        message: L10n.zh("信号详情或快捷跟单可发起新仓位。", en: "Open positions from signal detail or quick follow."),
                        systemImage: "briefcase"
                    )
                    .iosCard()
                }
            } else {
                ForEach(vm.openTargets) { target in
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        NavigationLink(value: IOSRoute.positionDetail(target)) {
                            positionInfoRow(target, showsProgress: true)
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("position-link-\(target.id)")

                        IOSHairlineDivider()

                        HStack(spacing: IOSSpacing.xs) {
                            Button {
                                closeDialogTarget = target
                            } label: {
                                HStack(spacing: IOSSpacing.xxs) {
                                    Text(target.kind == .paperOpen ? L10n.IOS.closePositionShort : L10n.IOS.reduce)
                                    if !target.isPaper {
                                        Text("LIVE")
                                            .font(IOSTheme.monoLabel)
                                    }
                                }
                            }
                            .buttonStyle(.iosDestructive)
                            .disabled(vm.actionInFlight)
                            .accessibilityIdentifier("quick-close-\(target.id)")

                            Button {
                                env.inspectSymbol(
                                    target.symbol,
                                    entryPrice: target.entryPrice,
                                    stopLoss: target.stopLoss,
                                    takeProfit: target.takeProfit
                                )
                            } label: {
                                Image(systemName: "chart.candlestick")
                                    .font(IOSTheme.bodyStrong)
                            }
                            .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                            .accessibilityLabel(L10n.IOS.klineTitle)
                        }
                    }
                    .iosCard()
                }
            }
        }
    }

    private var pendingOrdersSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.pendingOrders)
                Spacer()
                Text("\(vm.pendingTargets.count)")
                    .font(IOSTheme.mono)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            if !vm.pendingTargets.isEmpty {
                ForEach(vm.pendingTargets) { target in
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        NavigationLink(value: IOSRoute.positionDetail(target)) {
                            positionInfoRow(target, showsProgress: false)
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("pending-link-\(target.id)")

                        IOSHairlineDivider()

                        HStack(spacing: IOSSpacing.xs) {
                            Button {
                                cancelDialogTarget = target
                            } label: {
                                HStack(spacing: IOSSpacing.xxs) {
                                    Text(L10n.IOS.cancelOrderShort)
                                    if !target.isPaper {
                                        Text("LIVE")
                                            .font(IOSTheme.monoLabel)
                                    }
                                }
                            }
                            .buttonStyle(.iosSecondary(tint: IOSTheme.riskDanger))
                            .disabled(vm.actionInFlight)
                            .accessibilityIdentifier("quick-cancel-\(target.id)")

                            Spacer()
                        }
                    }
                    .iosCard()
                }
            }
        }
    }

    private func positionInfoRow(_ target: IOSPositionTarget, showsProgress: Bool) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(spacing: IOSSpacing.xs) {
                Text(target.symbol)
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.text)
                IOSBadge(
                    text: target.sideLabel,
                    color: target.isShort ? env.gainDownColor : env.gainUpColor
                )
                if !target.isPaper {
                    IOSBadge(text: (target.brokerMode ?? "LIVE").uppercased(), color: IOSTheme.info)
                }
                Spacer()
                if showsProgress {
                    PnLText(
                        value: target.unrealizedPnl ?? 0,
                        color: env.gainColor(for: target.unrealizedPnl ?? 0),
                        font: IOSTheme.mono
                    )
                } else if let px = target.entryPrice {
                    Text(IOSTheme.formatPrice(px))
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.text)
                }
                Image(systemName: "chevron.right")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
            }

            HStack {
                Text("\(L10n.IOS.quantity) \(formatQty(target.qty))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                Text("\(L10n.IOS.entryPrice) \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                if showsProgress, let pct = target.unrealizedPnlPct {
                    PnLText(value: pct, color: env.gainColor(for: pct), format: .percent, font: IOSTheme.monoLabel)
                } else if !showsProgress, let cur = target.currentPrice {
                    Text("\(L10n.IOS.currentPrice) \(IOSTheme.formatPrice(cur))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            if showsProgress, (target.stopLoss != nil || target.takeProfit != nil), let entry = target.entryPrice {
                IOSSLTPProgressBar(
                    entry: entry,
                    current: target.currentPrice ?? entry,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit,
                    side: target.isShort ? "short" : "long",
                    upColor: env.gainUpColor
                )
                .padding(.top, IOSSpacing.xxs)
            }
        }
        .contentShape(Rectangle())
    }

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

    private func toggleLiveActivity() {
        if env.liveActivityManager.isActive {
            Task { await env.liveActivityManager.stopAll() }
        } else {
            let top = vm.openTargets.max { abs($0.unrealizedPnl ?? 0) < abs($1.unrealizedPnl ?? 0) }
            let upnlPct = vm.equity > 0 ? (vm.unrealizedPnl / max(vm.equity - vm.unrealizedPnl, 1)) * 100 : 0
            Task {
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

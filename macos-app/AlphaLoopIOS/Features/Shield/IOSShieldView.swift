import SwiftUI

/// Tab 3: Risk Shield — Apple Health / Security Clarity.
/// - Zero arcade 88 progress ring, zero raw float dumps, zero raw English reason codes
/// - Human-readable guard water-levels, clean hairline rules table, unified 21-day PnL review
/// - Physical CoreHaptics Slide-to-Emergency-Stop lever at bottom
struct IOSShieldView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: ShieldViewModel
    @State private var showEmergencyConfirm = false
    @State private var showBarChart = false

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: ShieldViewModel(env: env))
    }

    private var warningGuardCount: Int {
        vm.guards.filter { guardStatusColor($0.status) != IOSTheme.riskSafe }.count
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                banners
                firewallStatusCard

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                        .padding(.top, IOSSpacing.sm)
                } else {
                    if !vm.activeLocks.isEmpty {
                        activeLocksSection
                    }
                    if !vm.guards.isEmpty {
                        guardsSection
                    }
                    if let rules = vm.riskRules {
                        rulesSection(rules)
                    }
                    journalSection
                    emergencyVaultSection
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.background)
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabShield)
        .navigationBarTitleDisplayMode(.large)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                IOSChannelNavPill(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }
            }
        }
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.realtimeSocket.riskRevision) {
            vm.scheduleRiskRefresh()
        }
        .onChange(of: env.journalRevision) {
            Task { await vm.refreshJournal() }
        }
        .confirmationDialog(
            L10n.IOS.confirmEmergencyStop,
            isPresented: $showEmergencyConfirm,
            titleVisibility: .visible
        ) {
            Button("\(L10n.IOS.confirmEmergencyStop) · LIVE", role: .destructive) {
                submitEmergencyStop()
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            Text(L10n.IOS.emergencyStopMessage)
        }
    }

    // MARK: - Banners

    @ViewBuilder
    private var banners: some View {
        VStack(spacing: IOSSpacing.xs) {
            if vm.isEmergencyLocked {
                IOSStatusBanner(message: L10n.IOS.emergencyLocked, kind: .error)
            }
            if let loadError = vm.loadError {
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
            if let actionError = vm.actionError, !actionError.isEmpty {
                IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
            }
            if let status = vm.statusMessage, !status.isEmpty {
                IOSStatusBanner(message: status, kind: .success, onDismiss: { vm.statusMessage = nil })
            }
        }
        .padding(.bottom, (vm.isEmergencyLocked || vm.loadError != nil || vm.actionError != nil || vm.statusMessage != nil) ? IOSSpacing.sm : 0)
    }

    private var swrErrorKeys: [String] {
        vm.sectionErrors.keys.filter { key in
            !(key == "risk" && vm.loadError != nil && vm.riskOverview == nil)
        }.sorted()
    }

    // MARK: - Apple Security Status Summary Card (Zero Decorative Progress Ring)

    private var firewallStatusCard: some View {
        let statusTitle: String = {
            if vm.isEmergencyLocked { return L10n.zh("全局熔断已锁定", en: "Emergency Lock Active") }
            if vm.isManualBlocked { return L10n.zh("已暂停新开仓", en: "New Entries Paused") }
            return L10n.zh("防线运行正常", en: "All Guards Healthy")
        }()

        let statusSubtitle: String = {
            if vm.isEmergencyLocked {
                return L10n.zh("全部策略已停机并锁定新开仓，需人工复核后解除。", en: "All strategies halted and entries locked until manual review.")
            }
            if vm.isManualBlocked {
                return L10n.zh("已拦截所有新开仓指令，已有持仓平仓与撤单不受影响。", en: "New entries blocked; position exits and cancels remain available.")
            }
            if warningGuardCount > 0 {
                return L10n.zh("全部风控门禁在线，有 \(warningGuardCount) 项指标接近警戒区间。", en: "Guards online; \(warningGuardCount) metric approaching warning threshold.")
            }
            return L10n.zh("全部风控阈值处于安全区间，自动执行门禁实时巡检中。", en: "All thresholds within safe limits; execution gates patrolling live.")
        }()

        let badgeColor: Color = vm.isEmergencyLocked ? IOSTheme.riskDanger : (vm.isManualBlocked ? IOSTheme.warning : IOSTheme.bull)

        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(statusTitle)
                    .font(.system(size: 18, weight: .bold))
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                if vm.isRiskActionBusy {
                    ProgressView().controlSize(.small)
                } else {
                    Text(vm.guards.isEmpty ? IOSTheme.localizedRiskState(vm.riskOverview?.state ?? "normal") : L10n.zh("\(vm.guards.count) 项门禁在线", en: "\(vm.guards.count) active"))
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(badgeColor)
                }
            }

            Text(statusSubtitle)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)

            Button {
                Task {
                    let ok = await vm.toggleBlockNewEntries { reason in
                        await env.biometricAuthenticate(reason: reason)
                    }
                    if ok {
                        env.portfolioRevision += 1
                        if let msg = vm.statusMessage { env.showToast(msg) }
                    } else {
                        IOSHaptics.warning()
                    }
                }
            } label: {
                Text(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(vm.isManualBlocked ? IOSTheme.primaryActionFg : IOSTheme.text)
                    .padding(.horizontal, 16)
                    .frame(height: 36)
                    .background(
                        vm.isManualBlocked ? IOSTheme.primaryActionBg : IOSTheme.surfaceElevated,
                        in: Capsule()
                    )
            }
            .buttonStyle(.iosCardPress)
            .disabled(vm.isRiskActionBusy)
            .accessibilityIdentifier("manual-block-toggle-button")
            .accessibilityLabel(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)
            .padding(.top, 2)
        }
        .iosCard(accentBorder: vm.isEmergencyLocked ? IOSTheme.riskDanger : nil)
    }

    // MARK: - Active Locks

    private var activeLocksSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.IOS.activeLocks)
                .padding(.top, 22)
                .padding(.bottom, 6)

            ForEach(Array(vm.activeLocks.enumerated()), id: \.offset) { idx, item in
                HStack(spacing: IOSSpacing.sm) {
                    Circle().fill(IOSTheme.riskDanger).frame(width: 7, height: 7)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(IOSTheme.localizedReasonCode(item.lock))
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        if let reason = item.reason, !reason.isEmpty {
                            Text(IOSTheme.localizedReasonCode(reason))
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    }
                    Spacer()
                }
                .padding(.vertical, 10)
                if idx < vm.activeLocks.count - 1 { IOSHairlineDivider() }
            }
        }
    }

    // MARK: - Hairline Guard Water-Levels (Human-Formatted Metrics)

    private var guardsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.IOS.riskGuards)
                .padding(.top, 24)
                .padding(.bottom, 6)

            ForEach(Array(vm.guards.enumerated()), id: \.element.id) { idx, guardItem in
                let color = guardStatusColor(guardItem.status)
                let usedFraction = guardItem.limitValue > 0 ? min(1.0, max(0.0, guardItem.currentValue / guardItem.limitValue)) : (1.0 - guardItem.remainingPct)
                IOSGuardBarRow(
                    title: guardItem.label,
                    statusColor: color,
                    progress: usedFraction,
                    currentText: IOSTheme.formatGuardMetric(key: guardItem.key, value: guardItem.currentValue),
                    limitText: IOSTheme.formatGuardMetric(key: guardItem.key, value: guardItem.limitValue),
                    isWarningOrDanger: color != IOSTheme.riskSafe,
                    reasons: guardItem.reasonCodes
                )
                .padding(.vertical, 12)

                if idx < vm.guards.count - 1 {
                    IOSHairlineDivider()
                }
            }
        }
    }

    // MARK: - Risk Rules Table

    private func rulesSection(_ rules: RiskRulesResponse) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.IOS.riskRules)
                .padding(.top, 24)
                .padding(.bottom, 10)

            VStack(spacing: 0) {
                ruleRow(L10n.IOS.dailyLossLimit, String(format: "%.1f%%", rules.dailyLossLimit))
                IOSHairlineDivider().padding(.leading, IOSSpacing.md)
                ruleRow(L10n.IOS.weeklyLossLimit, String(format: "%.1f%%", rules.weeklyLossLimit))
                IOSHairlineDivider().padding(.leading, IOSSpacing.md)
                ruleRow(L10n.IOS.maxDrawdown, String(format: "%.1f%%", rules.maxDrawdown))
                IOSHairlineDivider().padding(.leading, IOSSpacing.md)
                ruleRow(L10n.IOS.consecutiveLosses, L10n.zh("\(rules.consecutiveLossesLimit) 次", en: "\(rules.consecutiveLossesLimit)"))
                IOSHairlineDivider().padding(.leading, IOSSpacing.md)
                HStack {
                    Text(L10n.IOS.killSwitch)
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    Text("\(String(format: "%.0f%%", rules.killSwitch.threshold)) · \(rules.killSwitch.active ? L10n.IOS.enabled : L10n.IOS.disabled)")
                        .font(.system(size: 14, weight: .medium))
                        .monospacedDigit()
                        .foregroundStyle(rules.killSwitch.active ? IOSTheme.riskDanger : IOSTheme.textSecondary)
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.vertical, 13)
            }
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        }
    }

    private func ruleRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
            Spacer()
            Text(value)
                .font(.system(size: 14, weight: .medium))
                .monospacedDigit()
                .foregroundStyle(IOSTheme.textSecondary)
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.vertical, 13)
    }

    // MARK: - 21-Day Quant PnL Review & Trades

    private var journalSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.tradingJournal)
                .padding(.top, 24)

            if let summary = vm.summary {
                HStack(spacing: 0) {
                    journalSummaryStat(label: L10n.IOS.totalTrades, value: "\(summary.closedTrades)", tint: IOSTheme.text)
                    Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 28)
                    journalSummaryStat(label: L10n.IOS.winRate, value: String(format: "%.1f%%", summary.winRatePct), tint: IOSTheme.text, pad: 12)
                    Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 28)
                    journalSummaryStat(
                        label: L10n.IOS.realizedPnl,
                        value: IOSTheme.formatUSD(summary.totalRealizedPnlUsd, signed: true),
                        tint: env.gainColor(for: summary.totalRealizedPnlUsd),
                        pad: 12
                    )
                }
                .padding(.vertical, 12)
                .overlay(alignment: .bottom) { IOSHairlineDivider() }
            }

            if let days = vm.journal?.calendarPnl, !days.isEmpty {
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack {
                        Text(showBarChart ? L10n.zh("近 14 日盈亏分布", en: "14-Day Daily PnL") : L10n.zh("近 21 日盈亏热力复盘", en: "21-Day PnL"))
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        HStack(spacing: 2) {
                            chartModeButton(icon: "square.grid.3x3.fill", active: !showBarChart) {
                                withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) { showBarChart = false }
                            }
                            chartModeButton(icon: "chart.bar.fill", active: showBarChart) {
                                withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) { showBarChart = true }
                            }
                        }
                        .padding(2)
                        .background(IOSTheme.surface, in: Capsule())
                    }

                    if showBarChart {
                        IOSDailyPnlBarChart(days: days, upColor: env.gainUpColor, downColor: env.gainDownColor)
                    } else {
                        IOSPnlCalendarHeatmap(days: days, upColor: env.gainUpColor, downColor: env.gainDownColor, showHeader: false)
                    }
                }
                .iosCard(padding: IOSSpacing.md)
            }

            if vm.shouldShowTradesEmptyState {
                IOSEmptyStateView(
                    title: L10n.IOS.emptyTradesTitle,
                    message: L10n.zh("平仓成交后会自动汇总到此处进行复盘标注。", en: "Closed trades appear here for review and tagging."),
                    systemImage: "book.closed"
                )
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(vm.trades.enumerated()), id: \.element.id) { idx, trade in
                        tradeRow(trade)
                        if idx < vm.trades.count - 1 { IOSHairlineDivider() }
                    }
                }
            }
        }
    }

    private func tradeRow(_ trade: IOSJournalTradeItem) -> some View {
        let isShort = trade.side.lowercased() == "short" || trade.side.lowercased() == "sell"
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 11) {
                IOSAssetGlyph(symbol: trade.symbol, size: 32)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 5) {
                        Text(trade.symbol)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        Text(isShort ? L10n.IOS.short : L10n.IOS.long)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(isShort ? env.gainDownColor : env.gainUpColor)
                    }
                    Text("\(IOSTheme.formatPrice(trade.entryPrice)) → \(trade.exitPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                        .font(.system(size: 12))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd), font: IOSTheme.monoMetric)
                    Text(IOSTheme.formatPct(trade.pnlPct))
                        .font(.system(size: 12))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            if !trade.notes.isEmpty {
                Text(trade.notes)
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(2)
                    .padding(.leading, 43)
            }

            HStack {
                if let setup = trade.setupTag, !setup.isEmpty {
                    Text(setup)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                Button {
                    env.present(.journalTag(trade))
                } label: {
                    Text(L10n.IOS.reviewTag)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                }
                .buttonStyle(.plain)
            }
            .padding(.leading, 43)
        }
        .padding(.vertical, 12)
    }

    // MARK: - Physical CoreHaptics Emergency Stop Lever

    private var emergencyVaultSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                Text(L10n.zh("全局紧急熔断", en: "Global Emergency Stop"))
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.riskDanger)
                Spacer()
                Text("Face ID")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Text(L10n.zh("物理右滑并经 Face ID 二次确认后，立即停止全部策略并持久化全局锁仓。", en: "Slide with progressive resistance and Face ID to halt all strategies and lock entries."))
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
            IOSSlideToEmergencyStopView(
                isLocked: vm.isEmergencyLocked,
                isBusy: vm.isRiskActionBusy,
                onTrigger: { showEmergencyConfirm = true }
            )
            .padding(.top, 2)
        }
        .iosCard(accentBorder: IOSTheme.riskDanger.opacity(0.35), padding: IOSSpacing.md)
        .padding(.top, 20)
    }

    private func submitEmergencyStop() {
        guard !vm.isRiskActionBusy else { return }
        Task {
            let ok = await vm.emergencyStop { reason in
                await env.biometricAuthenticate(reason: reason)
            }
            if ok {
                IOSHaptics.emergencyImpact()
                env.portfolioRevision += 1
                env.showToast(vm.statusMessage ?? L10n.IOS.emergencyLocked)
            } else {
                IOSHaptics.warning()
            }
        }
    }

    private func guardStatusColor(_ status: String) -> Color {
        let s = status.lowercased()
        if s == "healthy" || s == "ok" || s == "normal" || s == "safe" || s == "pass" {
            return IOSTheme.riskSafe
        }
        if s == "warning" || s == "warn" || s == "watch" || s == "degraded" {
            return IOSTheme.warning
        }
        return IOSTheme.riskDanger
    }

    private func journalSummaryStat(label: String, value: String, tint: Color, pad: CGFloat = 0) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(IOSTheme.textSecondary)
            Text(value)
                .font(.system(size: 15, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(tint)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, pad)
    }

    private func chartModeButton(icon: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button {
            IOSHaptics.selection()
            action()
        } label: {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(active ? IOSTheme.primaryActionFg : IOSTheme.textMuted)
                .frame(width: 28, height: 24)
                .background(active ? IOSTheme.primaryActionBg : Color.clear, in: Capsule())
        }
        .buttonStyle(.plain)
    }
}

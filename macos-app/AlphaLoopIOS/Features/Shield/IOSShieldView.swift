import SwiftUI

struct IOSShieldView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: ShieldViewModel
    @State private var showEmergencyConfirm = false
    @State private var showBarChart = false

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: ShieldViewModel(env: env))
    }

    private var healthScore: Int {
        if vm.isEmergencyLocked { return 25 }
        let warnCount = vm.guards.filter { guardStatusColor($0.status) == IOSTheme.warning }.count
        let dangerCount = vm.guards.filter { guardStatusColor($0.status) == IOSTheme.riskDanger }.count
        let raw = 96 - (vm.isManualBlocked ? 8 : 0) - warnCount * 8 - dangerCount * 22
        return min(98, max(35, raw))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners
                firewallHeroCard

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                } else {
                    if !vm.activeLocks.isEmpty {
                        activeLocksSection
                    }
                    if !vm.guards.isEmpty {
                        guardsSection
                    }
                    if let rules = vm.riskRules {
                        rulesCard(rules)
                    }
                    journalSection
                    emergencyVaultCard
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.xs)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabShield)
        .navigationBarTitleDisplayMode(.inline)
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

    @ViewBuilder
    private var banners: some View {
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

    private var swrErrorKeys: [String] {
        vm.sectionErrors.keys.filter { key in
            !(key == "risk" && vm.loadError != nil && vm.riskOverview == nil)
        }.sorted()
    }

    // MARK: - Swiss Chronograph Firewall Readiness Bento

    private var firewallHeroCard: some View {
        let gaugeAccent: Color = (vm.isEmergencyLocked || healthScore < 60)
            ? IOSTheme.riskDanger
            : (vm.isManualBlocked || healthScore < 80 ? IOSTheme.warning : IOSTheme.riskSafe)

        return HStack(spacing: IOSSpacing.md) {
            IOSReadinessArcGauge(
                score: healthScore,
                subtitle: IOSTheme.localizedRiskState(vm.riskOverview?.state ?? "normal"),
                accent: gaugeAccent,
                size: 86
            )

            VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                HStack {
                    Text(L10n.zh("风控防火墙护盾", en: "Risk Firewall"))
                        .font(IOSTheme.cardTitle)
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    if vm.isRiskActionBusy {
                        ProgressView().controlSize(.small).tint(env.accountMode.accentColor)
                    }
                }

                Text(
                    vm.isManualBlocked
                        ? L10n.zh("已禁止新开仓 · 已有持仓平仓不受影响", en: "New entries blocked · exits still permitted")
                        : L10n.zh("执行门禁实时巡检中 · 防线状态正常", en: "Execution gates active & healthy")
                )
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
                    HStack(spacing: 6) {
                        Image(systemName: vm.isManualBlocked ? "lock.open.fill" : "hand.raised.fill")
                            .font(.system(size: 12, weight: .semibold))
                        Text(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)
                            .font(IOSTheme.captionText)
                            .fontWeight(.semibold)
                            .lineLimit(1)
                    }
                    .foregroundStyle(vm.isManualBlocked ? IOSTheme.riskSafe : IOSTheme.warning)
                    .padding(.horizontal, 12)
                    .frame(height: 36)
                    .background(
                        (vm.isManualBlocked ? IOSTheme.riskSafe : IOSTheme.warning).opacity(0.14),
                        in: Capsule()
                    )
                    .overlay(
                        Capsule().stroke((vm.isManualBlocked ? IOSTheme.riskSafe : IOSTheme.warning).opacity(0.35), lineWidth: 0.75)
                    )
                }
                .buttonStyle(.plain)
                .disabled(vm.isRiskActionBusy)
                .accessibilityIdentifier("manual-block-toggle-button")
                .accessibilityLabel(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)
            }
        }
        .iosCard(accentBorder: vm.isEmergencyLocked ? IOSTheme.riskDanger : nil)
    }

    private var activeLocksSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: L10n.IOS.activeLocks)
            VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                ForEach(Array(vm.activeLocks.enumerated()), id: \.offset) { _, item in
                    HStack(spacing: IOSSpacing.xs) {
                        IOSBadge(text: item.lock, color: IOSTheme.riskDanger)
                        if let reason = item.reason, !reason.isEmpty {
                            Text(reason)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .lineLimit(2)
                        }
                        Spacer()
                    }
                }
            }
            .iosCard(padding: IOSSpacing.sm)
        }
    }

    // MARK: - Custom Sleek Capsule Guard Bars

    private var guardsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: L10n.IOS.riskGuards)
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                ForEach(vm.guards) { guardItem in
                    IOSGuardBarRow(
                        title: guardItem.label,
                        status: guardItem.status,
                        statusColor: guardStatusColor(guardItem.status),
                        progress: guardItem.remainingPct,
                        currentText: formatGuardVal(guardItem.currentValue),
                        limitText: formatGuardVal(guardItem.limitValue),
                        reasons: guardItem.reasonCodes
                    )
                    if guardItem.id != vm.guards.last?.id {
                        IOSHairlineDivider()
                    }
                }
            }
            .iosCard(padding: IOSSpacing.sm)
        }
    }

    private func rulesCard(_ rules: RiskRulesResponse) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: L10n.IOS.riskRules)
            VStack(spacing: IOSSpacing.xs) {
                ruleRow(L10n.IOS.dailyLossLimit, String(format: "%.2f%%", rules.dailyLossLimit))
                IOSHairlineDivider()
                ruleRow(L10n.IOS.weeklyLossLimit, String(format: "%.2f%%", rules.weeklyLossLimit))
                IOSHairlineDivider()
                ruleRow(L10n.IOS.maxDrawdown, String(format: "%.2f%%", rules.maxDrawdown))
                IOSHairlineDivider()
                ruleRow(L10n.IOS.consecutiveLosses, "\(rules.consecutiveLossesLimit)")
                IOSHairlineDivider()
                HStack {
                    Text(L10n.IOS.killSwitch)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Text(String(format: "%.2f%%", rules.killSwitch.threshold))
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.text)
                    IOSBadge(
                        text: rules.killSwitch.active ? L10n.IOS.enabled : L10n.IOS.disabled,
                        color: rules.killSwitch.active ? IOSTheme.riskDanger : IOSTheme.riskSafe
                    )
                }
            }
            .iosCard(padding: IOSSpacing.sm)
        }
    }

    // MARK: - 21-Day Quant PnL Calendar Heatmap & Journal

    private var journalSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.tradingJournal)

            if let summary = vm.summary {
                HStack(spacing: 0) {
                    journalSummaryStat(label: L10n.IOS.totalTrades, value: "\(summary.closedTrades)", tint: IOSTheme.text)
                    Divider().frame(height: 28).overlay(IOSTheme.hairline)
                    journalSummaryStat(label: L10n.IOS.winRate, value: String(format: "%.1f%%", summary.winRatePct), tint: IOSTheme.text)
                    Divider().frame(height: 28).overlay(IOSTheme.hairline)
                    journalSummaryStat(
                        label: L10n.IOS.realizedPnl,
                        value: IOSTheme.formatUSD(summary.totalRealizedPnlUsd, signed: true),
                        tint: env.gainColor(for: summary.totalRealizedPnlUsd)
                    )
                }
                .padding(.vertical, 12)
                .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
                        .stroke(IOSTheme.hairline, lineWidth: 0.5)
                )
            }

            if let days = vm.journal?.calendarPnl, !days.isEmpty {
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack {
                        Text(showBarChart ? L10n.zh("近 14 日盈亏分布", en: "14-Day Daily PnL") : L10n.zh("近 21 日盈亏热力复盘", en: "21-Day PnL Heatmap"))
                            .font(IOSTheme.sectionTitle)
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
                        .background(Color.white.opacity(0.06), in: Capsule())
                    }

                    if showBarChart {
                        IOSDailyPnlBarChart(
                            days: days,
                            upColor: env.gainUpColor,
                            downColor: env.gainDownColor
                        )
                    } else {
                        IOSPnlCalendarHeatmap(
                            days: days,
                            upColor: env.gainUpColor,
                            downColor: env.gainDownColor,
                            showHeader: false
                        )
                    }
                }
                .iosCard(padding: IOSSpacing.sm)
            }

            if vm.shouldShowTradesEmptyState {
                IOSEmptyStateView(
                    title: L10n.IOS.emptyTradesTitle,
                    message: L10n.zh("平仓成交后会自动汇总到此处进行复盘标注。", en: "Closed trades appear here for review and tagging."),
                    systemImage: "book.closed"
                )
                .iosCard()
            } else {
                ForEach(vm.trades) { trade in
                    tradeCard(trade)
                }
            }
        }
    }

    private func tradeCard(_ trade: IOSJournalTradeItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: trade.symbol, size: 32)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text(trade.symbol)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(
                            text: trade.side.uppercased(),
                            color: trade.side.lowercased() == "short" || trade.side.lowercased() == "sell" ? env.gainDownColor : env.gainUpColor
                        )
                    }
                    Text("\(IOSTheme.formatPrice(trade.entryPrice)) → \(trade.exitPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd), font: IOSTheme.mono)
                    PnLText(value: trade.pnlPct, color: env.gainColor(for: trade.pnlPct), format: .percent, font: IOSTheme.monoLabel)
                }
            }

            if !trade.notes.isEmpty {
                Text(trade.notes)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(2)
            }

            HStack {
                if let setup = trade.setupTag, !setup.isEmpty {
                    IOSBadge(text: setup, color: env.accountMode.accentColor)
                }
                Spacer()
                Button {
                    env.present(.journalTag(trade))
                } label: {
                    Text(L10n.IOS.reviewTag)
                        .font(IOSTheme.captionText)
                        .fontWeight(.semibold)
                        .foregroundStyle(env.accountMode.accentColor)
                }
                .buttonStyle(.plain)
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    // MARK: - Dedicated Emergency Kill Switch Vault

    private var emergencyVaultCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                Text(L10n.zh("全局紧急熔断", en: "Global Emergency Stop"))
                    .font(IOSTheme.sectionTitle)
                    .foregroundStyle(IOSTheme.riskDanger)
                Spacer()
                IOSBadge(text: "Face ID", color: IOSTheme.riskDanger)
            }
            Text(L10n.zh("立即停止全部策略运行并由服务端持久化紧急锁定，需 Face ID 与二次确认。", en: "Stops all strategy runs and persists server-side emergency lock."))
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
            IOSSlideToEmergencyStopView(
                isLocked: vm.isEmergencyLocked,
                isBusy: vm.isRiskActionBusy,
                onTrigger: { showEmergencyConfirm = true }
            )
        }
        .iosCard(accentBorder: IOSTheme.riskDanger.opacity(0.65), padding: IOSSpacing.sm)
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

    private func formatGuardVal(_ value: Double) -> String {
        if abs(value) >= 100 { return String(format: "%.0f", value) }
        if abs(value) >= 1 { return String(format: "%.2f", value) }
        return String(format: "%.4f", value)
    }

    private func journalSummaryStat(label: String, value: String, tint: Color) -> some View {
        VStack(spacing: 3) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(.system(size: 15, weight: .bold, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(tint)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity)
    }

    private func chartModeButton(icon: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button {
            IOSHaptics.selection()
            action()
        } label: {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(active ? IOSTheme.text : IOSTheme.textMuted)
                .frame(width: 28, height: 24)
                .background(active ? Color.white.opacity(0.14) : Color.clear, in: Capsule())
        }
        .buttonStyle(.plain)
    }

    private func ruleRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Text(value)
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.text)
                .monospacedDigit()
        }
    }
}

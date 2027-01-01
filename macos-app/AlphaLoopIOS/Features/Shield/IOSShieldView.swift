import SwiftUI

struct IOSShieldView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: ShieldViewModel
    @State private var showEmergencyConfirm = false

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: ShieldViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                IOSAccountModeStrip(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }

                banners
                safetyControlsCard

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
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabShield)
        .navigationBarTitleDisplayMode(.inline)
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
        if vm.isManualBlocked {
            IOSStatusBanner(
                message: L10n.zh("禁止新开仓已生效 · 已有持仓平仓不受影响", en: "Manual entry block active · existing positions can still be closed"),
                kind: .warning
            )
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

    private var safetyControlsCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.md) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.riskState)
                Spacer()
                if vm.isRiskActionBusy {
                    ProgressView().tint(IOSTheme.accent)
                }
                IOSBadge(
                    text: (vm.riskOverview?.state ?? "normal").uppercased(),
                    color: (vm.isEmergencyLocked || vm.isManualBlocked) ? IOSTheme.riskDanger : IOSTheme.riskSafe
                )
            }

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
                HStack(spacing: IOSSpacing.xs) {
                    Image(systemName: vm.isManualBlocked ? "lock.open.fill" : "hand.raised.fill")
                    Text(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)
                        .font(IOSTheme.bodyStrong)
                }
            }
            .buttonStyle(.iosSecondary(tint: vm.isManualBlocked ? IOSTheme.riskSafe : IOSTheme.warning))
            .disabled(vm.isRiskActionBusy)
            .accessibilityIdentifier("manual-block-toggle-button")
            .accessibilityLabel(vm.isManualBlocked ? L10n.IOS.unblockWithFaceID : L10n.IOS.blockNewEntries)

            IOSHairlineDivider()

            VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                HStack {
                    Text(L10n.zh("全局紧急停止 E-STOP", en: "Global Emergency Stop"))
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.riskDanger)
                    Spacer()
                    IOSBadge(text: "LIVE", color: IOSTheme.riskDanger)
                }
                IOSSlideToEmergencyStopView(
                    isLocked: vm.isEmergencyLocked,
                    isBusy: vm.isRiskActionBusy,
                    onTrigger: { showEmergencyConfirm = true }
                )
                Text(L10n.zh("停止全部策略运行并由服务端持久化紧急锁定，需 Face ID 与二次确认。", en: "Stops all strategy runs and persists server-side emergency lock. Requires Face ID and confirmation."))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
        }
        .iosCard()
    }

    private var activeLocksSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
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
                        if let tid = item.tenantId {
                            Text("#\(tid)")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                }
            }
            .iosCard()
        }
    }

    private var guardsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.riskGuards)
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                ForEach(vm.guards) { guardItem in
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        HStack {
                            Text(guardItem.label)
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.text)
                            Spacer()
                            IOSBadge(
                                text: guardItem.status.uppercased(),
                                color: guardStatusColor(guardItem.status)
                            )
                        }
                        ProgressView(value: min(1, max(0, guardItem.remainingPct)))
                            .tint(guardStatusColor(guardItem.status))
                        HStack {
                            Text("\(L10n.zh("当前", en: "Now")) \(formatGuardVal(guardItem.currentValue))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                            Spacer()
                            Text("\(L10n.zh("上限", en: "Limit")) \(formatGuardVal(guardItem.limitValue))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                        if !guardItem.reasonCodes.isEmpty {
                            Text(guardItem.reasonCodes.joined(separator: " · "))
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    if guardItem.id != vm.guards.last?.id {
                        IOSHairlineDivider()
                    }
                }
            }
            .iosCard()
        }
    }

    private func rulesCard(_ rules: RiskRulesResponse) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.riskRules)
            VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                ruleRow(L10n.IOS.dailyLossLimit, String(format: "%.2f%%", rules.dailyLossLimit))
                ruleRow(L10n.IOS.weeklyLossLimit, String(format: "%.2f%%", rules.weeklyLossLimit))
                ruleRow(L10n.IOS.maxDrawdown, String(format: "%.2f%%", rules.maxDrawdown))
                ruleRow(L10n.IOS.consecutiveLosses, "\(rules.consecutiveLossesLimit)")
                ruleRow(L10n.zh("相关性阈值", en: "Correlation Limit"), String(format: "%.2f", rules.correlationThreshold))
                HStack {
                    Text(L10n.IOS.killSwitch)
                        .font(IOSTheme.bodyText)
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
            .iosCard()
        }
    }

    private var journalSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.tradingJournal)

            if let summary = vm.summary {
                LazyVGrid(
                    columns: [
                        GridItem(.flexible(), spacing: IOSSpacing.xs),
                        GridItem(.flexible(), spacing: IOSSpacing.xs),
                        GridItem(.flexible(), spacing: IOSSpacing.xs),
                    ],
                    spacing: IOSSpacing.xs
                ) {
                    MetricTile(label: L10n.IOS.totalTrades, value: "\(summary.closedTrades)")
                    MetricTile(label: L10n.IOS.winRate, value: String(format: "%.1f%%", summary.winRatePct))
                    MetricTile(
                        label: L10n.IOS.realizedPnl,
                        value: IOSTheme.formatUSD(summary.totalRealizedPnlUsd, signed: true),
                        valueColor: env.gainColor(for: summary.totalRealizedPnlUsd)
                    )
                }
            }

            if let days = vm.journal?.calendarPnl, !days.isEmpty {
                IOSPnlCalendarHeatmap(
                    days: days,
                    upColor: env.gainUpColor,
                    downColor: env.gainDownColor
                )
                .iosCard()

                VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                    IOSDailyPnlBarChart(
                        days: days,
                        upColor: env.gainUpColor,
                        downColor: env.gainDownColor
                    )
                }
                .iosCard()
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
            HStack(spacing: IOSSpacing.xs) {
                Text(trade.symbol)
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.text)
                IOSBadge(
                    text: trade.side.uppercased(),
                    color: trade.side.lowercased() == "short" || trade.side.lowercased() == "sell" ? env.gainDownColor : env.gainUpColor
                )
                Spacer()
                PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd), font: IOSTheme.mono)
            }

            HStack {
                PnLText(
                    value: trade.pnlPct,
                    color: env.gainColor(for: trade.pnlPct),
                    format: .percent,
                    font: IOSTheme.monoLabel
                )
                if let r = trade.rMultiple {
                    Text(String(format: "%.2fR", r))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(env.gainColor(for: r))
                }
                Spacer()
                Text("\(IOSTheme.formatPrice(trade.entryPrice)) → \(trade.exitPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            if trade.setupTag != nil || !trade.mistakeTags.isEmpty {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    if let setup = trade.setupTag, !setup.isEmpty {
                        IOSBadge(text: setup, color: IOSTheme.accent)
                    }
                    if !trade.mistakeTags.isEmpty {
                        Text(trade.mistakeTags.joined(separator: " · "))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.warning)
                    }
                }
            }

            if !trade.notes.isEmpty {
                Text(trade.notes)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(3)
            }

            IOSHairlineDivider()

            HStack {
                Spacer()
                Button {
                    env.present(.journalTag(trade))
                } label: {
                    Text(L10n.IOS.reviewTag)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.accent)
                        .padding(.horizontal, IOSSpacing.sm)
                        .frame(minHeight: 44)
                }
                .buttonStyle(.plain)
            }
        }
        .iosCard()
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

    private func ruleRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Text(value)
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.text)
                .monospacedDigit()
        }
    }
}

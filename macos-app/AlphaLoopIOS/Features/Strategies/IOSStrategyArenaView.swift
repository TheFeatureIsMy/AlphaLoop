import SwiftUI

struct IOSStrategyArenaView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: StrategyBotsViewModel
    @State private var stopConfirmDeployment: IOSDeploymentItem?
    @State private var showExecutionLogs = false

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: StrategyBotsViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners

                if vm.isLoading && !vm.hasLoadedOnce {
                    IOSSkeletonRows(count: 4)
                } else {
                    heroSummarySection

                    if vm.shouldShowEmptyState {
                        emptyBotsView
                    } else {
                        deploymentsSection
                    }

                    if !vm.modeRuns.isEmpty || !vm.ledgerEvents.isEmpty {
                        executionLogsDisclosure
                    }

                    Button {
                        IOSHaptics.selection()
                        env.selectedTab = .shield
                    } label: {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "book.pages.fill", tint: env.accountMode.accentColor)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.IOS.viewFullJournal)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.text)
                                Text(L10n.zh("查看 21 日盈亏热力图与逐笔成交复盘", en: "View 21-day PnL heatmap & trade journal"))
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        .iosCard(padding: IOSSpacing.sm)
                    }
                    .buttonStyle(.iosCardPress)
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.xs)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabStrategies)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                IOSChannelNavPill(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button {
                        Task {
                            if await vm.autoDiscover(openPaper: env.accountMode == .paper) {
                                IOSHaptics.orderSuccess()
                                if let msg = vm.statusMessage { env.showToast(msg) }
                            } else {
                                IOSHaptics.warning()
                            }
                        }
                    } label: {
                        Label(L10n.IOS.autoDiscover, systemImage: "sparkles")
                    }
                    .disabled(vm.isDiscovering)

                    Button {
                        env.navigate(to: .strategyReplay)
                    } label: {
                        Label(L10n.zh("策略回放演示", en: "Strategy Replay"), systemImage: "play.circle")
                    }
                } label: {
                    if vm.isDiscovering {
                        ProgressView().controlSize(.small).tint(env.accountMode.accentColor)
                    } else {
                        Image(systemName: "sparkles")
                            .font(.system(size: 16, weight: .semibold))
                            .foregroundStyle(env.accountMode.accentColor)
                    }
                }
            }
        }
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.portfolioRevision) {
            vm.scheduleRefresh()
        }
        .onChange(of: env.realtimeSocket.signalRevision) {
            vm.scheduleRefresh()
        }
        .confirmationDialog(
            L10n.IOS.stopBot,
            isPresented: Binding(
                get: { stopConfirmDeployment != nil },
                set: { if !$0 { stopConfirmDeployment = nil } }
            ),
            titleVisibility: .visible
        ) {
            if let dep = stopConfirmDeployment {
                Button("\(L10n.IOS.stopBot) · \(dep.name)", role: .destructive) {
                    runControl(dep: dep, action: "stop")
                }
                Button(L10n.IOS.cancel, role: .cancel) {}
            }
        } message: {
            if let dep = stopConfirmDeployment {
                Text(L10n.zh("停止「\(dep.name)」后将不再开新仓，已有持仓请在「态势」管理。", en: "Stopping prevents new entries. Manage open positions in Pulse."))
            }
        }
    }

    @ViewBuilder
    private var banners: some View {
        if let loadError = vm.loadError, vm.modeDeployments.isEmpty {
            IOSStatusBanner(
                message: loadError,
                kind: .error,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }

        ForEach(vm.sectionErrors.keys.sorted(), id: \.self) { key in
            if let msg = vm.sectionErrors[key], !(key == "deployments" && vm.modeDeployments.isEmpty && vm.loadError != nil) {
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

    // MARK: - Borderless Cumulative Automation Summary

    private var heroSummarySection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.realizedPnl)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                    PnLText(
                        value: vm.totalRealizedPnl,
                        color: env.gainColor(for: vm.totalRealizedPnl),
                        font: Font.system(size: 28, weight: .bold, design: .monospaced)
                    )
                }
                Spacer()
                HStack(spacing: 6) {
                    Circle()
                        .fill(vm.runningBotsCount > 0 ? IOSTheme.riskSafe : IOSTheme.textMuted)
                        .frame(width: 7, height: 7)
                    Text("\(vm.runningBotsCount)/\(vm.modeDeployments.count) \(L10n.zh("运行中", en: "Active"))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.text)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(IOSTheme.card, in: Capsule())
                .overlay(Capsule().stroke(IOSTheme.hairline, lineWidth: 0.5))
            }
        }
        .padding(.vertical, IOSSpacing.xxs)
    }

    private var emptyBotsView: some View {
        IOSEmptyStateView(
            title: L10n.IOS.emptyBotsTitle,
            message: L10n.IOS.emptyBotsMessage,
            systemImage: "cpu",
            actionTitle: env.accountMode == .live ? L10n.IOS.switchToPaper : L10n.IOS.autoDiscover,
            action: {
                if env.accountMode == .live {
                    env.switchAccountMode(to: .paper)
                } else {
                    Task {
                        if await vm.autoDiscover(openPaper: true) {
                            env.showToast(vm.statusMessage ?? L10n.IOS.autoDiscover)
                        }
                    }
                }
            }
        )
        .iosCard()
    }

    // MARK: - Quant Automation Engine Cards

    private var deploymentsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            ForEach(vm.modeDeployments) { dep in
                deploymentCard(dep)
            }
        }
    }

    private func deploymentCard(_ dep: IOSDeploymentItem) -> some View {
        let running = vm.isRunning(dep.status)
        let primarySymbol = dep.symbols.first ?? dep.brokerProvider
        let pnl = dep.realizedPnl ?? 0

        return VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: primarySymbol, size: 38)

                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        Text(dep.name)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                            .lineLimit(1)
                    }
                    HStack(spacing: 6) {
                        Circle()
                            .fill(running ? IOSTheme.riskSafe : IOSTheme.textMuted)
                            .frame(width: 6, height: 6)
                        Text(localizedBotStatus(dep.status, running: running))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(running ? IOSTheme.riskSafe : IOSTheme.textSecondary)
                        Text("· \(localizedProvider(dep.brokerProvider)) · \(dep.timeframeLabel)")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                            .lineLimit(1)
                    }
                }

                Spacer(minLength: 4)

                VStack(alignment: .trailing, spacing: 3) {
                    PnLText(value: pnl, color: env.gainColor(for: pnl), font: IOSTheme.monoMetric)
                    Text("\(dep.totalOrders) \(L10n.zh("笔", en: "ord"))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }

            // Symbol chips + budget
            HStack(spacing: IOSSpacing.xs) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(dep.symbols, id: \.self) { sym in
                            Button {
                                env.inspectSymbol(sym)
                            } label: {
                                Text(sym)
                                    .font(IOSTheme.monoLabel)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(IOSTheme.surface, in: Capsule())
                                    .foregroundStyle(env.accountMode.accentColor)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                if let budget = dep.capitalBudget {
                    Text(IOSTheme.formatUSD(budget))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            if let lastError = dep.lastError, !lastError.isEmpty {
                Text(lastError)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.riskDanger)
                    .lineLimit(2)
            }

            IOSHairlineDivider()

            // Restrained native automation controls (replaces clunky 3-box grey buttons)
            HStack(spacing: IOSSpacing.sm) {
                Button {
                    runControl(dep: dep, action: running ? "pause" : "resume")
                } label: {
                    HStack(spacing: 6) {
                        if vm.busyDeploymentId == dep.id {
                            ProgressView().controlSize(.small).tint(env.accountMode.accentColor)
                        } else {
                            Image(systemName: running ? "pause.fill" : "play.fill")
                                .font(.system(size: 11, weight: .bold))
                        }
                        Text(running ? L10n.IOS.pause : L10n.IOS.resume)
                            .font(IOSTheme.captionText)
                            .fontWeight(.semibold)
                    }
                    .foregroundStyle(running ? IOSTheme.text : IOSTheme.onAccent)
                    .padding(.horizontal, 14)
                    .frame(height: 34)
                    .background(
                        running ? IOSTheme.surfaceElevated : env.accountMode.accentColor,
                        in: Capsule()
                    )
                }
                .buttonStyle(.plain)
                .disabled(vm.busyDeploymentId != nil)

                Button {
                    runControl(dep: dep, action: "run-now")
                } label: {
                    Label(L10n.IOS.runNow, systemImage: "bolt.fill")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .padding(.horizontal, 12)
                        .frame(height: 34)
                        .background(IOSTheme.surface, in: Capsule())
                }
                .buttonStyle(.plain)
                .disabled(vm.busyDeploymentId != nil)

                Spacer()

                Menu {
                    Button(role: .destructive) {
                        stopConfirmDeployment = dep
                    } label: {
                        Label(L10n.IOS.stopBot, systemImage: "stop.circle")
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(width: 34, height: 34)
                        .background(IOSTheme.surface, in: Circle())
                }
                .disabled(vm.busyDeploymentId != nil)
            }
        }
        .iosCard(accentBorder: running ? IOSTheme.riskSafe.opacity(0.4) : nil, padding: IOSSpacing.sm)
    }

    // MARK: - Collapsible Execution Runs & Audit Ledger (Keeps Primary Feed Clean)

    private var executionLogsDisclosure: some View {
        let totalCount = vm.modeRuns.count + vm.ledgerEvents.count
        return DisclosureGroup(isExpanded: $showExecutionLogs) {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                if !vm.modeRuns.isEmpty {
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        Text(L10n.IOS.recentRuns)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                        ForEach(Array(vm.modeRuns.prefix(6).enumerated()), id: \.element.id) { idx, run in
                            let isOK = run.status.lowercased() == "completed" || run.status.lowercased() == "success"
                            HStack(spacing: IOSSpacing.sm) {
                                Circle()
                                    .fill(isOK ? IOSTheme.riskSafe : IOSTheme.warning)
                                    .frame(width: 7, height: 7)
                                Text(String(run.id.prefix(10)))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.text)
                                Spacer()
                                Text(run.mode.uppercased())
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                                IOSBadge(text: run.status.uppercased(), color: isOK ? IOSTheme.riskSafe : IOSTheme.warning)
                            }
                            if idx < min(vm.modeRuns.count, 6) - 1 {
                                IOSHairlineDivider()
                            }
                        }
                    }
                }

                if !vm.ledgerEvents.isEmpty {
                    if !vm.modeRuns.isEmpty { IOSHairlineDivider() }
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        Text(L10n.IOS.runLedger)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                        ForEach(vm.ledgerEvents.prefix(8)) { event in
                            HStack(alignment: .top, spacing: IOSSpacing.sm) {
                                Circle()
                                    .fill(env.accountMode.accentColor)
                                    .frame(width: 6, height: 6)
                                    .padding(.top, 5)
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack {
                                        Text(event.eventType)
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(env.accountMode.accentColor)
                                        Spacer()
                                        if let t = event.eventTime {
                                            Text(shortTimestamp(t))
                                                .font(IOSTheme.monoLabel)
                                                .foregroundStyle(IOSTheme.textMuted)
                                        }
                                    }
                                    if !event.detailSummary.isEmpty {
                                        Text(event.detailSummary)
                                            .font(IOSTheme.captionText)
                                            .foregroundStyle(IOSTheme.textSecondary)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .padding(.top, IOSSpacing.sm)
        } label: {
            HStack(spacing: IOSSpacing.sm) {
                IOSSettingsIconTile(systemImage: "list.bullet.rectangle", tint: IOSTheme.textMuted)
                VStack(alignment: .leading, spacing: 2) {
                    Text(L10n.zh("运行记录与审计台账", en: "Execution Runs & Ledger"))
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.text)
                    Text(L10n.zh("共 \(totalCount) 条执行与风控事件", en: "\(totalCount) run & audit events"))
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
        }
        .tint(IOSTheme.textSecondary)
        .iosCard(padding: IOSSpacing.sm)
    }

    private func localizedBotStatus(_ status: String, running: Bool) -> String {
        if running { return L10n.zh("自动巡航中", en: "Running") }
        switch status.lowercased() {
        case "paused": return L10n.zh("已暂停", en: "Paused")
        case "stopped": return L10n.zh("已停止", en: "Stopped")
        case "error", "failed": return L10n.zh("异常", en: "Error")
        default: return status.uppercased()
        }
    }

    private func localizedProvider(_ provider: String) -> String {
        if provider.lowercased() == "paper" { return L10n.IOS.modePaper }
        return provider.uppercased()
    }

    private func shortTimestamp(_ raw: String) -> String {
        if let tIdx = raw.firstIndex(of: "T") {
            let afterT = raw[raw.index(after: tIdx)...]
            return String(afterT.prefix(5))
        }
        return String(raw.prefix(16))
    }

    private func runControl(dep: IOSDeploymentItem, action: String) {
        Task {
            let ok = await vm.controlDeployment(id: dep.id, action: action)
            if ok {
                IOSHaptics.lightTap()
                if let msg = vm.statusMessage { env.showToast(msg) }
            } else {
                IOSHaptics.warning()
            }
        }
    }
}

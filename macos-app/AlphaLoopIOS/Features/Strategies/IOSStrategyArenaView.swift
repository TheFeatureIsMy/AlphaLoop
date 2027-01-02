import SwiftUI

/// Tab 2: Unified Strategies & Execution Cockpit.
/// - Clean Apple Stocks hairline strategy rows (zero neon green borders, zero pill-soup)
/// - Tapping any strategy pushes `IOSStrategyDetailView` with 120Hz Native Canvas Topology + live positions/orders
/// - Restrained monochrome primary button (`启动`) vs quiet neutral (`暂停`)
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
            VStack(alignment: .leading, spacing: 0) {
                banners

                if vm.isLoading && !vm.hasLoadedOnce {
                    IOSSkeletonRows(count: 4)
                        .padding(.top, IOSSpacing.sm)
                } else {
                    heroSummarySection

                    if vm.shouldShowEmptyState {
                        emptyBotsView
                            .padding(.top, IOSSpacing.md)
                    } else {
                        deploymentsSection
                    }

                    groupedNavigationRows
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.background)
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabStrategies)
        .navigationBarTitleDisplayMode(.large)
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
                        ProgressView().controlSize(.small)
                    } else {
                        Text(L10n.zh("发现", en: "Discover"))
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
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
                Text(L10n.zh("停止「\(dep.name)」后将不再开新仓，已有持仓可在详情页或「态势」管理。", en: "Stopping prevents new entries. Manage open positions in Detail or Pulse."))
            }
        }
    }

    @ViewBuilder
    private var banners: some View {
        VStack(spacing: IOSSpacing.xs) {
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
    }

    // MARK: - Split-Decimal Hero Realized PnL

    private var heroSummarySection: some View {
        VStack(alignment: .leading, spacing: 5) {
            IOSSplitCurrencyText(
                value: vm.totalRealizedPnl,
                signed: true,
                color: env.gainColor(for: vm.totalRealizedPnl),
                integerSize: 34,
                decimalSize: 22
            )
            HStack(spacing: 8) {
                Text(L10n.zh("累计已实现收益", en: "Cumulative Realized PnL"))
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text("\(vm.runningBotsCount)/\(vm.modeDeployments.count) \(L10n.zh("运行中", en: "Active"))")
                    .font(.system(size: 12, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(vm.runningBotsCount > 0 ? IOSTheme.bull : IOSTheme.textMuted)
            }
        }
        .padding(.bottom, 16)
        .overlay(alignment: .bottom) { IOSHairlineDivider() }
    }

    private var emptyBotsView: some View {
        IOSEmptyStateView(
            title: L10n.IOS.emptyBotsTitle,
            message: L10n.IOS.emptyBotsMessage,
            systemImage: "scope",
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
    }

    // MARK: - Hairline Unified Strategy Rows (Tap -> Strategy Detail with Native Canvas + Positions)

    private var deploymentsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.zh("运行引擎", en: "Engines"))
                .padding(.top, 20)
                .padding(.bottom, 4)

            ForEach(Array(vm.modeDeployments.enumerated()), id: \.element.id) { idx, dep in
                deploymentRow(dep)
                if idx < vm.modeDeployments.count - 1 {
                    IOSHairlineDivider()
                }
            }
        }
    }

    private func deploymentRow(_ dep: IOSDeploymentItem) -> some View {
        let running = vm.isRunning(dep.status)
        let primarySymbol = dep.symbols.first ?? dep.brokerProvider
        let pnl = dep.realizedPnl ?? 0

        return VStack(alignment: .leading, spacing: 10) {
            NavigationLink(value: IOSRoute.strategyDetail(dep)) {
                HStack(spacing: 11) {
                    IOSAssetGlyph(symbol: primarySymbol, size: 36)

                    VStack(alignment: .leading, spacing: 2) {
                        Text(dep.name)
                            .font(.system(size: 16, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                            .lineLimit(1)

                        HStack(spacing: 4) {
                            Text(localizedBotStatus(dep.status, running: running))
                                .foregroundStyle(running ? IOSTheme.bull : IOSTheme.textSecondary)
                            Text("· \(dep.totalOrders) \(L10n.zh("笔", en: "ord"))")
                                .foregroundStyle(IOSTheme.textSecondary)
                            if let budget = dep.capitalBudget {
                                Text("· \(IOSTheme.formatCompactUSD(budget))")
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                        .font(.system(size: 12))
                        .monospacedDigit()
                        .lineLimit(1)
                    }

                    Spacer(minLength: 4)

                    VStack(alignment: .trailing, spacing: 2) {
                        PnLText(value: pnl, color: env.gainColor(for: pnl), font: .system(size: 16, weight: .semibold))
                        Text(dep.symbols.first ?? dep.timeframeLabel)
                            .font(.system(size: 12))
                            .foregroundStyle(IOSTheme.textMuted)
                    }

                    Image(systemName: "chevron.right")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("strategy-link-\(dep.id)")

            if let lastError = dep.lastError, !lastError.isEmpty {
                Text(lastError)
                    .font(.system(size: 12))
                    .foregroundStyle(IOSTheme.riskDanger)
                    .lineLimit(2)
            }

            HStack(spacing: 8) {
                Button {
                    runControl(dep: dep, action: running ? "pause" : "resume")
                } label: {
                    HStack(spacing: 5) {
                        if vm.busyDeploymentId == dep.id {
                            ProgressView().controlSize(.small)
                        }
                        Text(running ? L10n.IOS.pause : L10n.zh("启动", en: "Start"))
                            .font(.system(size: 13, weight: .semibold))
                    }
                    .foregroundStyle(running ? IOSTheme.text : IOSTheme.primaryActionFg)
                    .padding(.horizontal, 16)
                    .frame(height: 32)
                    .background(running ? IOSTheme.surface : IOSTheme.primaryActionBg, in: Capsule())
                }
                .buttonStyle(.iosCardPress)
                .disabled(vm.busyDeploymentId != nil)

                Button {
                    runControl(dep: dep, action: "run-now")
                } label: {
                    Text(L10n.zh("立即评估", en: "Evaluate"))
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .padding(.horizontal, 13)
                        .frame(height: 32)
                        .background(IOSTheme.surface, in: Capsule())
                }
                .buttonStyle(.iosCardPress)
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
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                        .frame(width: 32, height: 32)
                }
                .disabled(vm.busyDeploymentId != nil)
            }
            .padding(.leading, 47)
        }
        .padding(.vertical, 14)
    }

    // MARK: - Clean Apple Grouped Drill-Down Rows

    private var groupedNavigationRows: some View {
        let totalEvents = vm.modeRuns.count + vm.ledgerEvents.count

        return VStack(spacing: IOSSpacing.md) {
            if totalEvents > 0 {
                DisclosureGroup(isExpanded: $showExecutionLogs) {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(vm.ledgerEvents.prefix(8)) { event in
                            HStack(alignment: .top, spacing: 8) {
                                Circle()
                                    .fill(IOSTheme.textMuted)
                                    .frame(width: 5, height: 5)
                                    .padding(.top, 6)
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack {
                                        Text(event.eventType.replacingOccurrences(of: "_", with: " "))
                                            .font(.system(size: 12, weight: .semibold))
                                            .foregroundStyle(IOSTheme.text)
                                        Spacer()
                                        if let t = event.eventTime {
                                            Text(shortTimestamp(t))
                                                .font(.system(size: 11))
                                                .foregroundStyle(IOSTheme.textMuted)
                                        }
                                    }
                                    if !event.detailSummary.isEmpty {
                                        Text(event.detailSummary)
                                            .font(.system(size: 12))
                                            .foregroundStyle(IOSTheme.textSecondary)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                }
                            }
                        }
                    }
                    .padding(.top, 10)
                } label: {
                    HStack {
                        Text(L10n.zh("运行记录与审计台账", en: "Execution Runs & Ledger"))
                            .font(IOSTheme.bodyText)
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        Text(L10n.zh("\(totalEvents) 条", en: "\(totalEvents)"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .tint(IOSTheme.textMuted)
                .padding(.horizontal, IOSSpacing.md)
                .padding(.vertical, 13)
                .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
            }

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
                        Image(systemName: "chevron.right")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    .padding(.horizontal, IOSSpacing.md)
                    .padding(.vertical, 14)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)

                IOSHairlineDivider().padding(.leading, IOSSpacing.md)

                Button {
                    IOSHaptics.selection()
                    env.selectedTab = .shield
                } label: {
                    HStack {
                        Text(L10n.zh("交易复盘与 21 日热力图", en: "Trade Journal & 21-Day Heatmap"))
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
            }
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        }
        .padding(.top, 20)
    }

    private func localizedBotStatus(_ status: String, running: Bool) -> String {
        if running { return L10n.zh("运行中", en: "Running") }
        switch status.lowercased() {
        case "paused": return L10n.zh("已暂停", en: "Paused")
        case "stopped": return L10n.zh("已停止", en: "Stopped")
        case "error", "failed": return L10n.zh("异常", en: "Error")
        default: return status.uppercased()
        }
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

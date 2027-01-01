import SwiftUI

struct IOSStrategyArenaView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: StrategyBotsViewModel
    @State private var stopConfirmDeployment: IOSDeploymentItem?

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: StrategyBotsViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                IOSAccountModeStrip(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }

                banners

                if vm.isLoading && !vm.hasLoadedOnce {
                    IOSSkeletonRows(count: 4)
                } else {
                    statsSection
                    actionRow

                    if vm.shouldShowEmptyState {
                        emptyBotsView
                    } else {
                        deploymentsSection
                    }

                    if !vm.modeRuns.isEmpty {
                        recentRunsSection
                    }

                    if !vm.ledgerEvents.isEmpty {
                        ledgerSection
                    }

                    Button {
                        env.selectedTab = .shield
                    } label: {
                        HStack {
                            Text(L10n.IOS.viewFullJournal)
                                .font(IOSTheme.bodyStrong)
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(IOSTheme.captionText)
                        }
                    }
                    .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabStrategies)
        .navigationBarTitleDisplayMode(.inline)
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
                Text(L10n.zh("停止后机器人将不再开新仓，已有持仓请在「态势」管理。", en: "Stopping prevents new entries. Manage open positions in Pulse."))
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

    private var statsSection: some View {
        HStack(alignment: .bottom, spacing: IOSSpacing.sm) {
            VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                Text(L10n.IOS.realizedPnl)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                PnLText(
                    value: vm.totalRealizedPnl,
                    color: env.gainColor(for: vm.totalRealizedPnl),
                    font: Font.system(size: 26, weight: .bold, design: .monospaced)
                )
            }
            Spacer()
            HStack(spacing: 6) {
                Circle()
                    .fill(vm.runningBotsCount > 0 ? IOSTheme.riskSafe : IOSTheme.textMuted)
                    .frame(width: 6, height: 6)
                Text("\(vm.runningBotsCount)/\(vm.modeDeployments.count) \(L10n.IOS.runningBots)")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.text)
            }
            .padding(.horizontal, IOSSpacing.sm)
            .padding(.vertical, 6)
            .background(IOSTheme.card, in: Capsule())
            .overlay(Capsule().stroke(IOSTheme.hairline, lineWidth: 0.5))
        }
        .padding(.vertical, IOSSpacing.xxs)
    }

    private var actionRow: some View {
        HStack(spacing: IOSSpacing.xs) {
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
                HStack(spacing: IOSSpacing.xxs) {
                    if vm.isDiscovering { ProgressView().controlSize(.small) }
                    Text(L10n.IOS.autoDiscover)
                        .font(IOSTheme.bodyStrong)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
            }
            .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
            .disabled(vm.isDiscovering)

            Button {
                env.navigate(to: .strategyReplay)
            } label: {
                Text(L10n.zh("策略回放", en: "Replay"))
                    .font(IOSTheme.bodyStrong)
            }
            .buttonStyle(.iosSecondary)
        }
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
        .iosCard()
    }

    private var deploymentsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            ForEach(vm.modeDeployments) { dep in
                deploymentCard(dep)
            }
        }
    }

    private func deploymentCard(_ dep: IOSDeploymentItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.xs) {
                Text(dep.name)
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.text)
                    .lineLimit(1)
                Spacer()
                IOSBadge(
                    text: dep.status.uppercased(),
                    color: vm.isRunning(dep.status) ? IOSTheme.riskSafe : IOSTheme.textSecondary
                )
            }

            HStack(spacing: IOSSpacing.xs) {
                IOSBadge(text: dep.brokerProvider.uppercased(), color: IOSTheme.info)
                if let mode = dep.executionMode, !mode.isEmpty {
                    IOSBadge(text: mode.uppercased(), color: mode.lowercased() == "paper" ? IOSTheme.accent : IOSTheme.riskDanger)
                }
                Text(dep.timeframeLabel)
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
            }

            if !dep.symbols.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: IOSSpacing.xs) {
                        ForEach(dep.symbols, id: \.self) { sym in
                            Button {
                                env.inspectSymbol(sym)
                            } label: {
                                Text(sym)
                                    .font(IOSTheme.monoLabel)
                                    .padding(.horizontal, IOSSpacing.xs)
                                    .frame(minHeight: 44)
                                    .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                                    .foregroundStyle(IOSTheme.accent)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }

            HStack {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.realizedPnl)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    PnLText(
                        value: dep.realizedPnl ?? 0,
                        color: env.gainColor(for: dep.realizedPnl ?? 0),
                        font: IOSTheme.mono
                    )
                }
                Spacer()
                VStack(alignment: .trailing, spacing: IOSSpacing.xxs) {
                    Text("\(L10n.zh("累计订单", en: "Orders")) \(dep.totalOrders)")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                    if let budget = dep.capitalBudget {
                        Text(IOSTheme.formatUSD(budget))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
            }

            if let lastError = dep.lastError, !lastError.isEmpty {
                Text(lastError)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.riskDanger)
                    .lineLimit(3)
            }

            IOSHairlineDivider()

            HStack(spacing: IOSSpacing.xs) {
                if vm.busyDeploymentId == dep.id {
                    ProgressView().tint(IOSTheme.accent)
                }
                if vm.isRunning(dep.status) {
                    smallActionButton(title: L10n.IOS.pause, action: "pause", dep: dep)
                } else {
                    smallActionButton(title: L10n.IOS.resume, action: "resume", dep: dep)
                }
                smallActionButton(title: L10n.IOS.runNow, action: "run-now", dep: dep)
                Button {
                    stopConfirmDeployment = dep
                } label: {
                    Text(L10n.IOS.stopBot)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.riskDanger)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(IOSTheme.surfaceElevated, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                }
                .buttonStyle(.plain)
                .disabled(vm.busyDeploymentId != nil)
            }
        }
        .iosCard()
    }

    private func smallActionButton(title: String, action: String, dep: IOSDeploymentItem) -> some View {
        Button {
            runControl(dep: dep, action: action)
        } label: {
            Text(title)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.text)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(IOSTheme.surfaceElevated, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
        }
        .buttonStyle(.plain)
        .disabled(vm.busyDeploymentId != nil || !IOSDeploymentAPI.allowedActions.contains(action))
    }

    private var recentRunsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.recentRuns)
            VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                ForEach(vm.modeRuns.prefix(8), id: \.id) { run in
                    HStack {
                        Text(String(run.id.prefix(12)))
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        IOSBadge(text: run.mode.uppercased(), color: IOSTheme.info)
                        IOSBadge(text: run.status.uppercased(), color: run.status.lowercased() == "completed" || run.status.lowercased() == "success" ? IOSTheme.riskSafe : IOSTheme.warning)
                    }
                    if run.id != vm.modeRuns.prefix(8).last?.id {
                        IOSHairlineDivider()
                    }
                }
            }
            .iosCard()
        }
    }

    private var ledgerSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.runLedger)
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                ForEach(vm.ledgerEvents.prefix(20)) { event in
                    VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                        HStack {
                            IOSBadge(text: event.eventType, color: IOSTheme.accent)
                            Spacer()
                            if let t = event.eventTime {
                                Text(t)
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
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .iosCard()
        }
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

import SwiftUI

/// Unified Strategy & Position Detail Cockpit:
/// Combines 120Hz Native SwiftUI Canvas Execution Pipeline + Live Positions & Pending Orders
/// + Parameters + Sticky Bottom Thumb-Zone Control Dock.
struct IOSStrategyDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var deployment: IOSDeploymentItem
    @State private var positions: [IOSPositionTarget] = []
    @State private var isRiskBlocked = false
    @State private var isBusy = false
    @State private var errorMsg: String?
    @State private var showStopConfirm = false

    init(env: IOSAppEnvironment, deployment: IOSDeploymentItem) {
        self.env = env
        _deployment = State(initialValue: deployment)
    }

    private var isRunning: Bool {
        let s = deployment.status.lowercased()
        return s == "running" || s == "active" || s == "enabled"
    }

    private var pnl: Double { deployment.realizedPnl ?? 0 }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                if let errorMsg, !errorMsg.isEmpty {
                    IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                }

                heroHeader
                IOSStrategyCanvasView(
                    deployment: deployment,
                    isRunning: isRunning,
                    isRiskBlocked: isRiskBlocked,
                    activePositionsCount: positions.count
                )

                relatedPositionsSection
                parametersSection
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .background(IOSTheme.background)
        .iosGlassNavigationChrome()
        .safeAreaInset(edge: .bottom) {
            stickyThumbControlDock
        }
        .navigationTitle(deployment.name)
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await loadTelemetry()
        }
        .refreshable {
            await loadTelemetry()
        }
        .confirmationDialog(
            L10n.IOS.stopBot,
            isPresented: $showStopConfirm,
            titleVisibility: .visible
        ) {
            Button("\(L10n.IOS.stopBot) · \(deployment.name)", role: .destructive) {
                Task { await sendControl("stop") }
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            Text(L10n.zh("停止后不再自动开新仓，已有持仓请在下方直接平仓或调整。", en: "Stops new automated entries. Manage open positions below."))
        }
    }

    // MARK: - Hero Header

    private var heroHeader: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Circle()
                    .fill(isRunning ? IOSTheme.bull : IOSTheme.textMuted)
                    .frame(width: 7, height: 7)
                Text(isRunning ? L10n.zh("运行中", en: "Running") : L10n.zh("已暂停", en: "Paused"))
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(isRunning ? IOSTheme.bull : IOSTheme.textSecondary)
                Text("· \(deployment.timeframeLabel) · \(deployment.symbols.joined(separator: ", "))")
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(1)
            }

            IOSSplitCurrencyText(
                value: pnl,
                signed: true,
                color: env.gainColor(for: pnl),
                integerSize: 34,
                decimalSize: 22
            )

            HStack(spacing: 14) {
                Text("\(L10n.zh("累计成交", en: "Orders")) \(deployment.totalOrders)")
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                if let upnl = deployment.unrealizedPnl, abs(upnl) > 0.01 {
                    Text("\(L10n.IOS.unrealizedPnl) \(IOSTheme.formatUSD(upnl, signed: true))")
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(env.gainColor(for: upnl))
                }
            }
            .monospacedDigit()
        }
    }

    // MARK: - Unified Live Positions & Orders for This Strategy

    private var relatedPositionsSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                IOSSectionLabel(text: L10n.zh("关联持仓与挂单", en: "Positions & Orders"))
                Spacer()
                Text(L10n.zh("\(positions.count) 笔", en: "\(positions.count)"))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            .padding(.bottom, 6)

            if positions.isEmpty {
                Text(L10n.zh("当前标的暂无活跃持仓或挂单。", en: "No active positions or orders for this strategy's symbols."))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
                    .padding(.vertical, 12)
            } else {
                ForEach(Array(positions.enumerated()), id: \.element.id) { idx, target in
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
                                    Text("· \(target.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                        .foregroundStyle(IOSTheme.textSecondary)
                                }
                                .font(.system(size: 12))
                                .monospacedDigit()
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                PnLText(
                                    value: target.unrealizedPnl ?? 0,
                                    color: env.gainColor(for: target.unrealizedPnl ?? 0),
                                    font: IOSTheme.monoMetric
                                )
                                if let pct = target.unrealizedPnlPct {
                                    Text(IOSTheme.formatPct(pct))
                                        .font(.system(size: 12))
                                        .foregroundStyle(IOSTheme.textSecondary)
                                        .monospacedDigit()
                                }
                            }
                            Image(systemName: "chevron.right")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        .padding(.vertical, 12)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)

                    if idx < positions.count - 1 { IOSHairlineDivider() }
                }
            }
        }
    }

    // MARK: - Strategy Parameters Hairline Table

    private var parametersSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            IOSSectionLabel(text: L10n.zh("策略参数", en: "Parameters"))
                .padding(.bottom, 8)

            VStack(spacing: 0) {
                paramRow(L10n.zh("资金预算", en: "Budget"), deployment.capitalBudget.map { IOSTheme.formatUSD($0) } ?? "—")
                IOSHairlineDivider()
                paramRow(L10n.zh("单笔风险", en: "Risk / Trade"), deployment.riskPerTradePct.map { String(format: "%.1f%%", $0) } ?? "—")
                IOSHairlineDivider()
                paramRow(L10n.zh("默认止损 / 止盈", en: "Default SL / TP"), "\(deployment.stopLossPct.map { String(format: "%.1f%%", $0) } ?? "—") / \(deployment.takeProfitPct.map { String(format: "%.1f%%", $0) } ?? "—")")
                IOSHairlineDivider()
                paramRow(L10n.zh("执行通道", en: "Venue"), deployment.brokerProvider.lowercased() == "paper" ? L10n.IOS.modePaper : deployment.brokerProvider.uppercased())
            }
            .padding(.horizontal, IOSSpacing.md)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        }
    }

    private func paramRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Text(value)
                .font(IOSTheme.monoMetric)
                .monospacedDigit()
                .foregroundStyle(IOSTheme.text)
        }
        .padding(.vertical, 12)
    }

    // MARK: - Sticky Bottom Thumb-Zone Control Dock

    private var stickyThumbControlDock: some View {
        HStack(spacing: 10) {
            Button {
                Task { await sendControl("run-now") }
            } label: {
                Text(L10n.zh("立即评估", en: "Evaluate"))
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                    .frame(maxWidth: .infinity, minHeight: 46)
                    .background(IOSTheme.surface, in: Capsule())
            }
            .buttonStyle(.iosCardPress)
            .disabled(isBusy)

            Button {
                Task { await sendControl(isRunning ? "pause" : "resume") }
            } label: {
                HStack(spacing: 6) {
                    if isBusy { ProgressView().controlSize(.small) }
                    Text(isRunning ? L10n.zh("暂停策略", en: "Pause") : L10n.zh("启动策略", en: "Start"))
                        .font(.system(size: 15, weight: .semibold))
                }
                .foregroundStyle(IOSTheme.primaryActionFg)
                .frame(maxWidth: .infinity, minHeight: 46)
                .background(IOSTheme.primaryActionBg, in: Capsule())
            }
            .buttonStyle(.iosCardPress)
            .disabled(isBusy)

            Button {
                showStopConfirm = true
            } label: {
                Image(systemName: "stop.fill")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(IOSTheme.riskDanger)
                    .frame(width: 46, height: 46)
                    .background(IOSTheme.riskDanger.opacity(0.14), in: Circle())
            }
            .buttonStyle(.iosCardPress)
            .disabled(isBusy)
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.top, 10)
        .padding(.bottom, 10)
        .background(.ultraThinMaterial)
        .overlay(alignment: .top) { IOSHairlineDivider() }
    }

    // MARK: - Telemetry Loading & Control

    private func loadTelemetry() async {
        let symSet = Set(deployment.symbols.map { $0.uppercased() })
        let brokerAPI = IOSBrokerAPI(client: env.client)
        if env.accountMode == .paper {
            if let list = try? await brokerAPI.getPaperPositions(status: nil, refresh: false, limit: 100) {
                let allTargets: [IOSPositionTarget] = list.compactMap(IOSPositionTarget.from)
                positions = allTargets.filter { target in
                    let isActive = target.kind == .paperOpen || target.kind == .paperPending
                    let matchesSymbol = symSet.isEmpty || symSet.contains(target.symbol.uppercased())
                    return isActive && matchesSymbol
                }
            }
        } else if let overview = try? await brokerAPI.getBrokerOverview() {
            let pos = overview.positions.map(IOSPositionTarget.from).filter { symSet.isEmpty || symSet.contains($0.symbol.uppercased()) }
            let ords = overview.orders.filter { IOSPositionTarget.isOpenBrokerOrder($0.status) }.map(IOSPositionTarget.from).filter { symSet.isEmpty || symSet.contains($0.symbol.uppercased()) }
            positions = pos + ords
        }

        if let risk = try? await APIRiskBFF(client: env.client).getOverview() {
            isRiskBlocked = risk.emergencyLocked || risk.activeLocks.contains { $0.lock == "manual_block" }
        }
    }

    private func sendControl(_ action: String) async {
        guard !isBusy else { return }
        isBusy = true
        errorMsg = nil
        defer { isBusy = false }

        do {
            _ = try await IOSDeploymentAPI(client: env.client).controlDeployment(id: deployment.id, action: action)
            if action == "pause" { deployment.status = "paused" }
            else if action == "resume" { deployment.status = "running" }
            else if action == "stop" { deployment.status = "stopped" }
            IOSHaptics.orderSuccess()
            env.portfolioRevision += 1
            env.showToast(action == "run-now" ? L10n.zh("已触发策略评估", en: "Evaluation triggered") : L10n.zh("策略状态已更新", en: "Strategy updated"))
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }
}

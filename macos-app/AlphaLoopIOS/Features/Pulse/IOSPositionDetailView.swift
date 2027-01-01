import SwiftUI

struct IOSPositionDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: PositionDetailViewModel
    @State private var pendingFraction: Double = 1.0
    @State private var showCloseDialog = false
    @State private var showCancelDialog = false

    init(env: IOSAppEnvironment, target: IOSPositionTarget) {
        self.env = env
        _vm = State(initialValue: PositionDetailViewModel(env: env, target: target))
    }

    private var target: IOSPositionTarget { vm.target }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners

                if vm.isInitialLoading {
                    HStack(spacing: IOSSpacing.xs) {
                        ProgressView().tint(IOSTheme.accent)
                        Text(L10n.IOS.loading)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                if vm.positionGone && !vm.isBusy {
                    IOSEmptyStateView(
                        title: target.canCancelOrder ? L10n.IOS.cancelledSuccess : L10n.IOS.closedSuccess,
                        message: L10n.zh("该仓位或挂单已不在当前通道的活跃列表中。", en: "This position or order is no longer active in this channel."),
                        systemImage: "checkmark.circle",
                        actionTitle: L10n.IOS.done,
                        action: { env.popLast() }
                    )
                    .iosCard()
                } else {
                    headerCard
                    metricsGrid
                    sltpCard
                    actionSection
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .navigationTitle(target.canCancelOrder ? L10n.IOS.pendingOrders : L10n.IOS.positionDetail)
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .confirmationDialog(
            L10n.IOS.confirmCloseTitle,
            isPresented: $showCloseDialog,
            titleVisibility: .visible
        ) {
            Button(closeDialogConfirmTitle, role: .destructive) {
                submitClose()
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            Text(closeDialogMessage)
        }
        .confirmationDialog(
            L10n.IOS.confirmCancelTitle,
            isPresented: $showCancelDialog,
            titleVisibility: .visible
        ) {
            Button(cancelDialogConfirmTitle, role: .destructive) {
                submitCancel()
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            Text(cancelDialogMessage)
        }
    }

    @ViewBuilder
    private var banners: some View {
        if let err = vm.actionError, !err.isEmpty {
            IOSStatusBanner(message: err, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let sectionErr = vm.sectionErrors["position"] {
            IOSStatusBanner(
                message: "\(sectionErr) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
    }

    private var headerCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.xs) {
                Text(target.symbol)
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                IOSBadge(
                    text: target.sideLabel,
                    color: target.isShort ? env.gainDownColor : env.gainUpColor
                )
                if !target.isPaper {
                    IOSBadge(text: "LIVE", color: IOSTheme.riskDanger)
                }
                Spacer()
            }

            HStack(alignment: .firstTextBaseline, spacing: IOSSpacing.sm) {
                PnLText(
                    value: target.unrealizedPnl ?? 0,
                    color: env.gainColor(for: target.unrealizedPnl ?? 0)
                )
                if let pct = target.unrealizedPnlPct {
                    PnLText(
                        value: pct,
                        color: env.gainColor(for: pct),
                        format: .percent,
                        font: IOSTheme.mono
                    )
                }
                Spacer()
                if let lev = target.leverage, lev > 0 {
                    IOSBadge(text: String(format: "%.0fx", lev), color: IOSTheme.info)
                }
            }

            HStack {
                Text("\(L10n.IOS.brokerChannel): \(target.provider.uppercased())")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text(target.isPaper ? L10n.IOS.modePaper : L10n.IOS.modeLive)
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
        .iosCard()
    }

    private var metricsGrid: some View {
        LazyVGrid(
            columns: [GridItem(.flexible(), spacing: IOSSpacing.xs), GridItem(.flexible(), spacing: IOSSpacing.xs)],
            spacing: IOSSpacing.xs
        ) {
            MetricTile(label: L10n.IOS.entryPrice, value: priceText(target.entryPrice))
            MetricTile(label: L10n.IOS.currentPrice, value: priceText(target.currentPrice))
            MetricTile(label: L10n.IOS.quantity, value: formatQty(target.qty))
            MetricTile(label: L10n.IOS.positionValue, value: positionValueText)
            MetricTile(label: L10n.IOS.marginMode, value: target.marginMode?.uppercased() ?? "—")
            MetricTile(label: L10n.IOS.liquidationPrice, value: priceText(target.liquidationPrice))
        }
    }

    @ViewBuilder
    private var sltpCard: some View {
        if target.stopLoss != nil || target.takeProfit != nil {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                IOSSectionLabel(text: "\(L10n.IOS.stopLoss) / \(L10n.IOS.takeProfit)")
                IOSSLTPProgressBar(
                    entry: target.entryPrice ?? target.currentPrice ?? 0,
                    current: target.currentPrice ?? target.entryPrice ?? 0,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit,
                    side: target.isShort ? "short" : "long",
                    upColor: env.gainUpColor
                )
            }
            .iosCard()
        }
    }

    @ViewBuilder
    private var actionSection: some View {
        if target.canClosePosition {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack {
                    IOSSectionLabel(text: L10n.IOS.closePosition)
                    Spacer()
                    if !target.isPaper || env.accountMode == .live {
                        IOSBadge(text: "LIVE", color: IOSTheme.riskDanger)
                    }
                    if vm.isBusy {
                        ProgressView().tint(IOSTheme.accent)
                    }
                }

                if target.kind == .paperOpen {
                    Button {
                        pendingFraction = 1.0
                        showCloseDialog = true
                    } label: {
                        HStack {
                            Text("\(L10n.IOS.closePositionShort) 100%")
                            if !target.isPaper {
                                Text("· LIVE")
                            }
                        }
                    }
                    .buttonStyle(.iosDestructive)
                    .disabled(vm.isBusy)
                    .accessibilityIdentifier("position-detail-close-button")
                } else {
                    HStack(spacing: IOSSpacing.xs) {
                        fractionButton(fraction: 0.25, title: "\(L10n.IOS.reduce) 25%", identifier: "position-detail-reduce-25")
                        fractionButton(fraction: 0.5, title: "\(L10n.IOS.reduce) 50%", identifier: "position-detail-reduce-50")
                        fractionButton(fraction: 1.0, title: "\(L10n.IOS.closePositionShort) 100%", identifier: "position-detail-close-button")
                    }
                }

                Text(
                    target.isPaper
                        ? L10n.zh("内部模拟账本平仓不受服务端禁止新开仓开关限制。", en: "Internal paper close is unaffected by the broker entry block switch.")
                        : L10n.zh("券商平仓使用 reduce_only 市价单。若手动禁止新开仓拦截请求，将完整展示服务端原因。", en: "Broker close uses reduce_only market orders. Firewall rejections are shown verbatim.")
                )
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textMuted)
            }
            .iosCard()
        }

        if target.canCancelOrder {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack {
                    IOSSectionLabel(text: L10n.IOS.cancelOrder)
                    Spacer()
                    if !target.isPaper || env.accountMode == .live {
                        IOSBadge(text: "LIVE", color: IOSTheme.riskDanger)
                    }
                    if vm.isBusy {
                        ProgressView().tint(IOSTheme.accent)
                    }
                }
                Button {
                    showCancelDialog = true
                } label: {
                    HStack {
                        Text(L10n.IOS.cancelOrder)
                        if !target.isPaper {
                            Text("· LIVE")
                        }
                    }
                }
                .buttonStyle(.iosDestructive)
                .disabled(vm.isBusy)
                .accessibilityIdentifier("position-detail-cancel-button")
            }
            .iosCard()
        }
    }

    private func fractionButton(fraction: Double, title: String, identifier: String) -> some View {
        Button {
            pendingFraction = fraction
            showCloseDialog = true
        } label: {
            VStack(spacing: IOSSpacing.xxs) {
                Text(title)
                    .font(IOSTheme.bodyStrong)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                if !target.isPaper {
                    Text("LIVE")
                        .font(IOSTheme.monoLabel)
                }
            }
        }
        .buttonStyle(.iosDestructive)
        .disabled(vm.isBusy)
        .accessibilityIdentifier(identifier)
    }

    private var closeDialogConfirmTitle: String {
        target.isPaper ? L10n.IOS.confirmCloseTitle : "\(L10n.IOS.confirmCloseTitle) · LIVE"
    }

    private var cancelDialogConfirmTitle: String {
        target.isPaper ? L10n.IOS.confirmCancelTitle : "\(L10n.IOS.confirmCancelTitle) · LIVE"
    }

    private var closeDialogMessage: String {
        let qty = IOSOrderSizing.closeQuantity(positionQty: target.qty, fraction: pendingFraction, symbol: target.symbol)
        let channel = target.isPaper ? L10n.IOS.modePaper : target.provider.uppercased()
        let pct = Int((pendingFraction * 100).rounded())
        return "\(target.symbol) · \(channel) · \(pct)% · \(L10n.IOS.quantity) \(formatQty(qty))"
    }

    private var cancelDialogMessage: String {
        let channel = target.isPaper ? L10n.IOS.modePaper : target.provider.uppercased()
        return "\(target.symbol) · \(channel) · \(L10n.IOS.quantity) \(formatQty(target.qty))"
    }

    private func submitClose() {
        guard !vm.isBusy else { return }
        let fraction = pendingFraction
        let requiresBiometric = PositionDetailViewModel.requiresBiometric(
            target: target,
            accountMode: env.accountMode,
            biometricLiveGate: env.biometricLiveGate
        )
        Task {
            let ok = await vm.closePosition(
                fraction: fraction,
                requiresBiometric: requiresBiometric,
                biometricGate: { reason in await env.biometricAuthenticate(reason: reason) }
            )
            if ok {
                IOSHaptics.orderSuccess()
                env.portfolioRevision += 1
                if fraction >= 0.999 || vm.positionGone {
                    env.showToast(L10n.IOS.closedSuccess)
                    env.popLast()
                } else {
                    env.showToast(L10n.IOS.reduceSuccess)
                    await vm.refresh(force: true)
                }
            } else {
                IOSHaptics.warning()
            }
        }
    }

    private func submitCancel() {
        guard !vm.isBusy else { return }
        let requiresBiometric = PositionDetailViewModel.requiresBiometric(
            target: target,
            accountMode: env.accountMode,
            biometricLiveGate: env.biometricLiveGate
        )
        Task {
            let ok = await vm.cancelOrder(
                requiresBiometric: requiresBiometric,
                biometricGate: { reason in await env.biometricAuthenticate(reason: reason) }
            )
            if ok {
                IOSHaptics.orderSuccess()
                env.portfolioRevision += 1
                env.showToast(L10n.IOS.cancelledSuccess)
                env.popLast()
            } else {
                IOSHaptics.warning()
            }
        }
    }

    private func priceText(_ value: Double?) -> String {
        guard let value, value > 0 else { return "—" }
        return IOSTheme.formatPrice(value)
    }

    private func formatQty(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.0f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }

    private var positionValueText: String {
        if let size = target.sizeUsdt, size > 0 { return IOSTheme.formatUSD(size) }
        if let price = target.currentPrice ?? target.entryPrice, price > 0 {
            return IOSTheme.formatUSD(target.qty * price)
        }
        return "—"
    }
}

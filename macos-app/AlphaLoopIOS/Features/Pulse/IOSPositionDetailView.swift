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
    private var channelAccent: Color { target.isPaper ? IOSTheme.paperAccent : IOSTheme.accent }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                banners

                if vm.isInitialLoading {
                    IOSSkeletonRows(count: 3)
                } else if vm.positionGone && !vm.isBusy {
                    IOSEmptyStateView(
                        title: target.canCancelOrder ? L10n.IOS.cancelledSuccess : L10n.IOS.closedSuccess,
                        message: L10n.zh("该仓位或挂单已不在当前通道的活跃列表中。", en: "This position or order is no longer active in this channel."),
                        systemImage: "checkmark.circle",
                        actionTitle: L10n.IOS.done,
                        action: { env.popLast() }
                    )
                    .iosCard()
                } else {
                    heroHeader
                    sltpCard
                    keyStatsCard
                    executionNote
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .safeAreaInset(edge: .bottom) {
            if !vm.positionGone && (target.canClosePosition || target.canCancelOrder) {
                stickyActionDock
            }
        }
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

    // MARK: - Banners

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

    // MARK: - Borderless Hero Header (Apple Stocks Style)

    private var heroHeader: some View {
        let pnl = target.unrealizedPnl ?? 0
        let pnlColor = env.gainColor(for: pnl)
        let sideColor = target.isShort ? env.gainDownColor : env.gainUpColor

        return VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: target.symbol, size: 40)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Text(target.symbol)
                            .font(.system(size: 20, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(text: target.sideLabel, color: sideColor)
                        if let lev = target.leverage, lev > 0 {
                            IOSBadge(text: String(format: "%.0f×", lev), color: IOSTheme.info)
                        }
                    }

                    HStack(spacing: 6) {
                        Circle()
                            .fill(channelAccent)
                            .frame(width: 6, height: 6)
                        Text("\(target.isPaper ? L10n.IOS.modePaper : L10n.IOS.modeLive) · \(target.provider.uppercased())")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                Spacer()
            }

            VStack(alignment: .leading, spacing: 4) {
                Text(target.canCancelOrder ? L10n.IOS.pendingOrders : L10n.IOS.unrealizedPnl)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)

                HStack(alignment: .firstTextBaseline, spacing: IOSSpacing.sm) {
                    PnLText(
                        value: pnl,
                        color: pnlColor,
                        font: IOSTheme.heroNumber
                    )
                    if let pct = target.unrealizedPnlPct {
                        Text(String(format: "%+.2f%%", pct))
                            .font(.system(size: 13, weight: .semibold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(pnlColor)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(pnlColor.opacity(0.14), in: Capsule())
                    }
                }
            }
            .padding(.top, 2)
        }
    }

    // MARK: - SL / TP Protection Card

    @ViewBuilder
    private var sltpCard: some View {
        if target.stopLoss != nil || target.takeProfit != nil {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack {
                    IOSSectionLabel(text: L10n.zh("止损与止盈保护区间", en: "SL / TP Protection Band"))
                    Spacer()
                    if let current = target.currentPrice, current > 0 {
                        Text(IOSTheme.formatPrice(current))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                IOSSLTPProgressBar(
                    entry: target.entryPrice ?? target.currentPrice ?? 0,
                    current: target.currentPrice ?? target.entryPrice ?? 0,
                    stopLoss: target.stopLoss,
                    takeProfit: target.takeProfit,
                    side: target.isShort ? "short" : "long",
                    upColor: env.gainUpColor
                )

                IOSHairlineDivider()

                HStack(spacing: IOSSpacing.sm) {
                    protectionStat(
                        label: L10n.IOS.stopLoss,
                        value: priceText(target.stopLoss),
                        tint: target.stopLoss != nil ? IOSTheme.riskDanger : IOSTheme.textMuted
                    )
                    Spacer()
                    protectionStat(
                        label: L10n.IOS.entryPrice,
                        value: priceText(target.entryPrice),
                        tint: IOSTheme.text
                    )
                    Spacer()
                    protectionStat(
                        label: L10n.IOS.takeProfit,
                        value: priceText(target.takeProfit),
                        tint: target.takeProfit != nil ? env.gainUpColor : IOSTheme.textMuted,
                        alignment: .trailing
                    )
                }
            }
            .iosCard()
        }
    }

    private func protectionStat(
        label: String,
        value: String,
        tint: Color,
        alignment: HorizontalAlignment = .leading
    ) -> some View {
        VStack(alignment: alignment, spacing: 2) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(IOSTheme.mono)
                .monospacedDigit()
                .foregroundStyle(tint)
        }
    }

    // MARK: - Key Stats Hairline Grid (Replaces 6 Heavy MetricTile Boxes)

    private var keyStatsCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.zh("仓位明细", en: "Position Metrics"))

            VStack(spacing: 0) {
                statRow(
                    leftTitle: L10n.IOS.entryPrice,
                    leftValue: priceText(target.entryPrice),
                    rightTitle: L10n.IOS.currentPrice,
                    rightValue: priceText(target.currentPrice)
                )
                IOSHairlineDivider().padding(.vertical, 10)
                statRow(
                    leftTitle: L10n.IOS.quantity,
                    leftValue: formatQty(target.qty),
                    rightTitle: L10n.IOS.positionValue,
                    rightValue: positionValueText
                )
                IOSHairlineDivider().padding(.vertical, 10)
                statRow(
                    leftTitle: L10n.IOS.marginMode,
                    leftValue: target.marginMode?.uppercased() ?? "—",
                    rightTitle: L10n.IOS.liquidationPrice,
                    rightValue: priceText(target.liquidationPrice),
                    rightTint: target.liquidationPrice != nil ? IOSTheme.warning : IOSTheme.text
                )
            }
        }
        .iosCard()
    }

    private func statRow(
        leftTitle: String,
        leftValue: String,
        rightTitle: String,
        rightValue: String,
        rightTint: Color = IOSTheme.text
    ) -> some View {
        HStack(spacing: IOSSpacing.md) {
            VStack(alignment: .leading, spacing: 3) {
                Text(leftTitle)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
                Text(leftValue)
                    .font(IOSTheme.mono)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            VStack(alignment: .leading, spacing: 3) {
                Text(rightTitle)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
                Text(rightValue)
                    .font(IOSTheme.mono)
                    .monospacedDigit()
                    .foregroundStyle(rightTint)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    // MARK: - Subtle Execution Note

    private var executionNote: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: target.isPaper ? "info.circle" : "shield.lefthalf.filled")
                .font(.system(size: 13))
                .foregroundStyle(target.isPaper ? IOSTheme.textMuted : IOSTheme.warning)
                .padding(.top, 1)
            Text(
                target.isPaper
                    ? L10n.zh("内部模拟账本平仓不受服务端禁止新开仓开关限制。", en: "Internal paper close is unaffected by the broker entry block switch.")
                    : L10n.zh("券商平仓采用 reduce_only 市价单执行；若被风控防火墙拦截，将完整返回服务端原因。", en: "Broker close uses reduce_only market orders. Firewall rejections are shown verbatim.")
            )
            .font(IOSTheme.captionText)
            .foregroundStyle(IOSTheme.textMuted)
            .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 4)
    }

    // MARK: - Sticky Frosted Action Dock

    private var stickyActionDock: some View {
        VStack(spacing: IOSSpacing.xs) {
            if target.canClosePosition {
                if target.kind == .paperOpen {
                    closeFullButton
                } else {
                    HStack(spacing: IOSSpacing.xs) {
                        reducePillButton(fraction: 0.25, title: "\(L10n.IOS.reduce) 25%", identifier: "position-detail-reduce-25")
                        reducePillButton(fraction: 0.50, title: "\(L10n.IOS.reduce) 50%", identifier: "position-detail-reduce-50")
                    }
                    closeFullButton
                }
            }

            if target.canCancelOrder {
                Button {
                    showCancelDialog = true
                } label: {
                    HStack(spacing: 8) {
                        if vm.isBusy {
                            ProgressView().tint(IOSTheme.riskDanger)
                        } else {
                            Image(systemName: "xmark.circle.fill")
                                .font(.system(size: 15, weight: .semibold))
                        }
                        Text(target.isPaper ? L10n.IOS.cancelOrder : "\(L10n.IOS.cancelOrder) · LIVE")
                            .font(.system(size: 15, weight: .semibold))
                    }
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .foregroundStyle(IOSTheme.riskDanger)
                    .background(IOSTheme.riskDanger.opacity(0.16), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                            .stroke(IOSTheme.riskDanger.opacity(0.38), lineWidth: 0.75)
                    )
                }
                .buttonStyle(.iosCardPress)
                .disabled(vm.isBusy)
                .accessibilityIdentifier("position-detail-cancel-button")
            }
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.top, 12)
        .padding(.bottom, 10)
        .background(.ultraThinMaterial)
        .overlay(alignment: .top) {
            IOSHairlineDivider()
        }
    }

    private var closeFullButton: some View {
        Button {
            pendingFraction = 1.0
            showCloseDialog = true
        } label: {
            HStack(spacing: 8) {
                if vm.isBusy {
                    ProgressView().tint(Color.white)
                } else {
                    Image(systemName: "bolt.slash.fill")
                        .font(.system(size: 14, weight: .semibold))
                }
                Text(target.isPaper ? "\(L10n.IOS.closePositionShort) 100%" : "\(L10n.IOS.closePositionShort) 100% · LIVE")
                    .font(.system(size: 15, weight: .semibold))
            }
            .frame(maxWidth: .infinity, minHeight: 48)
            .foregroundStyle(Color.white)
            .background(
                LinearGradient(
                    colors: [IOSTheme.riskDanger, IOSTheme.riskDanger.opacity(0.84)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
            )
        }
        .buttonStyle(.iosCardPress)
        .disabled(vm.isBusy)
        .accessibilityIdentifier("position-detail-close-button")
    }

    private func reducePillButton(fraction: Double, title: String, identifier: String) -> some View {
        Button {
            pendingFraction = fraction
            showCloseDialog = true
        } label: {
            Text(title)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(IOSTheme.text)
                .frame(maxWidth: .infinity, minHeight: 42)
                .background(Color.white.opacity(0.08), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        .stroke(IOSTheme.hairline, lineWidth: 0.5)
                )
        }
        .buttonStyle(.iosCardPress)
        .disabled(vm.isBusy)
        .accessibilityIdentifier(identifier)
    }

    // MARK: - Confirmation Dialogs & Actions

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

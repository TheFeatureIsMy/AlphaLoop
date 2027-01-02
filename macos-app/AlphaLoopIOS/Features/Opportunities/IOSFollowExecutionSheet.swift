import SwiftUI
import UIKit

/// Robinhood / Revolut / Apple Pay inspired Trade Ticket:
/// - Zero nested boxes, zero glowing neon borders, zero 15-pill chaos
/// - Clean hairline key-value inputs + native segmented control + monochrome white/black primary CTA
struct IOSFollowExecutionSheet: View {
    @Bindable var env: IOSAppEnvironment
    private let draft: IOSFollowDraft

    @State private var isShort: Bool
    @State private var isLimit = false
    @State private var priceText: String
    @State private var riskPct: Double = 1.0
    @State private var leverage: Double
    @State private var stopLossText: String
    @State private var takeProfitText: String
    @State private var accountEquity: Double
    @State private var provider = "okx"
    @State private var isSubmitting = false
    @State private var errorMsg: String?
    @State private var showLiveConfirm = false
    @State private var didAutoFillPrice = false

    init(env: IOSAppEnvironment, draft: IOSFollowDraft) {
        self.env = env
        self.draft = draft
        _isShort = State(initialValue: draft.side.lowercased() == "sell" || draft.side.lowercased() == "short")
        _priceText = State(initialValue: draft.referencePrice.map { Self.inputString($0) } ?? "")
        _stopLossText = State(initialValue: draft.stopLoss.map { Self.inputString($0) } ?? "")
        _takeProfitText = State(initialValue: draft.takeProfit.map { Self.inputString($0) } ?? "")
        _leverage = State(initialValue: draft.market == "a_share" ? 1.0 : (env.accountMode == .live ? 3.0 : 1.0))
        _accountEquity = State(initialValue: env.accountMode == .paper ? 100000 : 50000)
    }

    private var isLiveChannel: Bool { env.accountMode == .live }
    private var isAShare: Bool { draft.market == "a_share" || IOSMarketInference.market(for: draft.symbol) == "a_share" }
    private var entryPrice: Double { Double(priceText) ?? 0 }
    private var parsedSL: Double? { Double(stopLossText).flatMap { $0 > 0 ? $0 : nil } }
    private var parsedTP: Double? { Double(takeProfitText).flatMap { $0 > 0 ? $0 : nil } }
    private var effectiveSL: Double {
        parsedSL ?? (entryPrice > 0 ? entryPrice * (isShort ? 1.03 : 0.97) : 0)
    }
    private var effectiveLeverage: Double { isAShare ? 1.0 : leverage }

    private var plan: IOSOrderSizingPlan {
        IOSOrderSizing.positionPlan(
            accountEquity: accountEquity,
            riskPct: riskPct,
            entryPrice: max(0, entryPrice),
            stopLoss: effectiveSL,
            takeProfit: parsedTP,
            leverage: effectiveLeverage,
            market: isAShare ? "a_share" : draft.market
        )
    }

    private var canSubmit: Bool {
        !isSubmitting && entryPrice > 0 && effectiveSL > 0 && entryPrice != effectiveSL && plan.qty > 0
    }

    private var rewardRiskRatio: Double? {
        guard let tp = parsedTP, entryPrice > 0, effectiveSL > 0 else { return nil }
        let risk = abs(entryPrice - effectiveSL)
        let reward = abs(tp - entryPrice)
        guard risk > 0, reward > 0 else { return nil }
        return reward / risk
    }

    var body: some View {
        NavigationStack {
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: IOSSpacing.md) {
                    directionSegmentedControl
                    orderTicketRows
                    riskSelectorRow
                    leverageSelectorRow
                    sizingSummaryCard
                    aShareTicketButtons

                    if let errorMsg, !errorMsg.isEmpty {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.top, IOSSpacing.xs)
                .padding(.bottom, 96)
            }
            .safeAreaInset(edge: .bottom) {
                stickyPrimaryDock
            }
            .background(IOSTheme.background)
            .navigationTitle(draft.symbol)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.close) { env.dismissSheet() }
                        .foregroundStyle(IOSTheme.textSecondary)
                        .accessibilityIdentifier("follow-sheet-close")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Text(isLiveChannel ? L10n.IOS.modeLive : L10n.IOS.modePaper)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(isLiveChannel ? IOSTheme.warning : IOSTheme.textSecondary)
                }
            }
            .task { await loadAccountAndReference() }
            .confirmationDialog(
                L10n.IOS.confirmLiveOrder,
                isPresented: $showLiveConfirm,
                titleVisibility: .visible
            ) {
                Button("\(L10n.IOS.confirmLiveOrder) · LIVE", role: .destructive) {
                    Task { await submitOrder(forcePaper: false) }
                }
                Button(L10n.IOS.cancel, role: .cancel) {}
            } message: {
                Text("\(draft.symbol) · \(isShort ? L10n.IOS.short : L10n.IOS.long) · \(provider.uppercased()) · \(L10n.IOS.quantity) \(formatQty(plan.qty))")
            }
        }
    }

    // MARK: - Native Segmented Control (Buy Long / Sell Short)

    private var directionSegmentedControl: some View {
        Picker("", selection: $isShort) {
            Text(L10n.zh("买入做多", en: "Buy Long")).tag(false)
            Text(L10n.zh("卖出做空", en: "Sell Short")).tag(true)
        }
        .pickerStyle(.segmented)
        .onChange(of: isShort) { _, _ in IOSHaptics.selection() }
    }

    // MARK: - Clean Hairline Order Ticket Rows (Zero Grey Input Boxes)

    private var orderTicketRows: some View {
        VStack(spacing: 0) {
            if isLiveChannel {
                HStack {
                    Text(L10n.IOS.brokerChannel)
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Picker(L10n.IOS.brokerChannel, selection: $provider) {
                        ForEach(liveProviders, id: \.self) { item in
                            Text(item.uppercased()).tag(item)
                        }
                    }
                    .pickerStyle(.menu)
                    .tint(IOSTheme.text)
                }
                .padding(.vertical, 12)
                IOSHairlineDivider()
            }

            HStack {
                Text(L10n.zh("委托类型", en: "Order Type"))
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Menu {
                    Button(L10n.IOS.marketOrder) { isLimit = false }
                    Button(L10n.IOS.limitOrder) { isLimit = true }
                } label: {
                    HStack(spacing: 4) {
                        Text(isLimit ? L10n.IOS.limitOrder : L10n.IOS.marketOrder)
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Image(systemName: "chevron.down")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }
            }
            .padding(.vertical, 13)
            IOSHairlineDivider()

            ticketInputRow(
                label: isLimit ? L10n.IOS.limitOrder : L10n.zh("参考价格", en: "Reference Price"),
                placeholder: "0.00",
                text: $priceText,
                valueColor: IOSTheme.text,
                id: "follow-price-field"
            )
            IOSHairlineDivider()

            ticketInputRow(
                label: "\(L10n.IOS.stopLoss) (SL)",
                placeholder: "0.00",
                text: $stopLossText,
                valueColor: IOSTheme.riskDanger,
                id: "follow-sl-field"
            )
            IOSHairlineDivider()

            ticketInputRow(
                label: "\(L10n.IOS.takeProfit) (TP)",
                placeholder: L10n.zh("可选", en: "Optional"),
                text: $takeProfitText,
                valueColor: env.gainUpColor,
                id: nil
            )
            IOSHairlineDivider()
        }
    }

    private func ticketInputRow(
        label: String,
        placeholder: String,
        text: Binding<String>,
        valueColor: Color,
        id: String?
    ) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer(minLength: 12)
            TextField(placeholder, text: text)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .font(.system(size: 17, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(valueColor)
                .modifier(OptionalIdentifierModifier(id: id))
        }
        .padding(.vertical, 13)
    }

    // MARK: - Monochrome Risk % Selector

    private var riskSelectorRow: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(L10n.zh("单笔风险预算", en: "Risk Budget"))
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text(IOSTheme.formatUSD(plan.riskBudget))
                    .font(.system(size: 13, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
            }
            HStack(spacing: 6) {
                ForEach([0.5, 1.0, 1.5, 2.0], id: \.self) { pct in
                    monochromePill(
                        title: String(format: "%.1f%%", pct),
                        active: abs(riskPct - pct) < 0.01
                    ) {
                        riskPct = pct
                    }
                }
            }
        }
        .padding(.top, 2)
    }

    // MARK: - Monochrome Leverage Selector

    @ViewBuilder
    private var leverageSelectorRow: some View {
        if isAShare {
            HStack {
                Text(L10n.IOS.leverage)
                    .font(.system(size: 13))
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text(L10n.zh("1× · A 股现货", en: "1× · A-share Cash"))
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(IOSTheme.textMuted)
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text(L10n.IOS.leverage)
                        .font(.system(size: 13))
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Text(String(format: "%.0f×", leverage))
                        .font(.system(size: 13, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.text)
                }
                HStack(spacing: 6) {
                    ForEach([1.0, 2.0, 3.0, 5.0, 10.0], id: \.self) { lev in
                        monochromePill(
                            title: String(format: "%.0f×", lev),
                            active: abs(leverage - lev) < 0.01
                        ) {
                            leverage = lev
                        }
                    }
                }
            }
        }
    }

    private func monochromePill(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button {
            IOSHaptics.selection()
            action()
        } label: {
            Text(title)
                .font(.system(size: 13, weight: .semibold))
                .monospacedDigit()
                .frame(maxWidth: .infinity, minHeight: 34)
                .background(active ? IOSTheme.primaryActionBg : IOSTheme.card, in: Capsule())
                .foregroundStyle(active ? IOSTheme.primaryActionFg : IOSTheme.textSecondary)
        }
        .buttonStyle(.plain)
    }

    // MARK: - Apple Pay Style Sizing Summary Card

    private var sizingSummaryCard: some View {
        VStack(spacing: 8) {
            summaryRow(L10n.zh("预计数量", en: "Est. Quantity"), formatQty(plan.qty))
            summaryRow(L10n.zh("名义价值", en: "Notional Value"), IOSTheme.formatUSD(plan.notional))
            summaryRow(L10n.zh("占用保证金", en: "Est. Margin"), IOSTheme.formatUSD(plan.margin))
            summaryRow(L10n.zh("止损距离", en: "Stop Distance"), String(format: "%.2f%%", plan.stopDistancePct), valueColor: IOSTheme.riskDanger)
            if let rr = rewardRiskRatio {
                summaryRow(L10n.zh("预期盈亏比", en: "Reward / Risk"), String(format: "%.2f×", rr), valueColor: env.gainUpColor)
            }
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.vertical, 14)
        .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
    }

    private func summaryRow(_ label: String, _ value: String, valueColor: Color = IOSTheme.text) -> some View {
        HStack {
            Text(label)
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Text(value)
                .font(.system(size: 14, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(valueColor)
        }
    }

    // MARK: - Optional A-share Ticket Buttons

    @ViewBuilder
    private var aShareTicketButtons: some View {
        if isLiveChannel && isAShare {
            HStack(spacing: IOSSpacing.xs) {
                Button { copyTicketToPasteboard() } label: {
                    Label(L10n.IOS.copyTicket, systemImage: "doc.on.doc")
                }
                .buttonStyle(.iosSecondary)

                if let sid = draft.signalId, !sid.isEmpty {
                    Button { Task { await pushServerTicket(sid) } } label: {
                        Label(L10n.IOS.pushTicket, systemImage: "paperplane")
                    }
                    .buttonStyle(.iosSecondary)
                    .disabled(isSubmitting)
                }
            }
        }
    }

    // MARK: - Sticky High-Contrast Primary CTA Dock

    private var stickyPrimaryDock: some View {
        VStack(spacing: 0) {
            IOSHairlineDivider()
            Button {
                if isLiveChannel {
                    showLiveConfirm = true
                } else {
                    Task { await submitOrder(forcePaper: false) }
                }
            } label: {
                HStack(spacing: 8) {
                    if isSubmitting {
                        ProgressView().tint(isLiveChannel ? Color.white : IOSTheme.primaryActionFg)
                    }
                    Text(
                        isSubmitting
                            ? L10n.IOS.loading
                            : (isLiveChannel ? "\(L10n.IOS.confirmLiveOrder) · LIVE" : "\(L10n.IOS.placeOrder) · \(draft.symbol)")
                    )
                    .font(.system(size: 16, weight: .semibold))
                }
                .foregroundStyle(isLiveChannel ? Color.white : IOSTheme.primaryActionFg)
                .frame(maxWidth: .infinity)
                .frame(height: 50)
                .background(
                    (isLiveChannel ? IOSTheme.riskDanger : IOSTheme.primaryActionBg).opacity(canSubmit ? 1.0 : 0.35),
                    in: Capsule()
                )
            }
            .buttonStyle(.iosCardPress)
            .disabled(!canSubmit)
            .accessibilityIdentifier("follow-submit-button")
            .padding(.horizontal, IOSSpacing.md)
            .padding(.vertical, 12)
        }
        .background(.ultraThinMaterial)
    }

    // MARK: - Data & Execution

    private var liveProviders: [String] {
        var list = ["okx", "alpaca", "longport", "futu", "qmt_bridge"]
        if !list.contains(provider) { list.insert(provider, at: 0) }
        return list
    }

    private func loadAccountAndReference() async {
        let brokerAPI = IOSBrokerAPI(client: env.client)
        if env.accountMode == .paper {
            if let acct = try? await brokerAPI.getPaperAccount(), acct.equity > 0 {
                accountEquity = acct.equity
            }
        } else if let overview = try? await brokerAPI.getBrokerOverview() {
            let sum = overview.accounts.reduce(0) { $0 + $1.equity }
            if sum > 0 { accountEquity = sum }
            if let first = overview.accounts.first?.provider, !first.isEmpty {
                provider = first
            }
        }

        if entryPrice <= 0 {
            if let bars = try? await IOSMarketAPI(client: env.client).getCandles(symbol: draft.symbol, timeframe: "15m", limit: 5),
               let last = bars.last, last.close > 0 {
                priceText = Self.inputString(last.close)
            }
        }
        if !didAutoFillPrice, entryPrice > 0 {
            didAutoFillPrice = true
            if stopLossText.isEmpty {
                stopLossText = Self.inputString(entryPrice * (isShort ? 1.03 : 0.97))
            }
        }
    }

    private func submitOrder(forcePaper: Bool) async {
        guard canSubmit else { return }
        isSubmitting = true
        errorMsg = nil
        defer { isSubmitting = false }

        let providerName = forcePaper ? "paper" : (isLiveChannel ? provider : "paper")
        if !forcePaper && isLiveChannel && env.biometricLiveGate {
            let auth = await env.biometricAuthenticate(reason: L10n.IOS.confirmLiveOrder)
            switch auth {
            case .success: break
            case .failure(let error):
                IOSHaptics.warning()
                errorMsg = error.localizedDescription
                return
            }
        }

        let body = IOSBrokerOrderRequestBody(
            symbol: draft.symbol,
            side: isShort ? "sell" : "buy",
            qty: plan.qty,
            orderType: isLimit ? "limit" : "market",
            limitPrice: isLimit ? entryPrice : nil,
            timeInForce: isLimit ? "gtc" : "day",
            providerName: providerName,
            stopLoss: parsedSL ?? effectiveSL,
            takeProfit: parsedTP,
            tdMode: (!isAShare && effectiveLeverage > 1) ? "cross" : nil,
            leverage: isAShare ? 1.0 : effectiveLeverage
        )

        do {
            _ = try await IOSBrokerAPI(client: env.client).placeBrokerOrder(body)
            IOSHaptics.orderSuccess()
            env.portfolioRevision += 1
            env.dismissSheet()
            env.showToast(L10n.IOS.followSuccess)
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }

    private func copyTicketToPasteboard() {
        UIPasteboard.general.string = ticketText()
        IOSHaptics.lightTap()
        env.showToast(L10n.IOS.copyTicket)
    }

    private func pushServerTicket(_ signalId: String) async {
        isSubmitting = true
        defer { isSubmitting = false }
        do {
            let res = try await IOSSignalAPI(client: env.client).pushOrderTicket(id: signalId)
            env.showToast(res.sent == false ? L10n.zh("挂单票已生成，通知通道未送达", en: "Ticket created, push channel not confirmed") : L10n.IOS.pushTicket)
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }

    private func ticketText() -> String {
        var lines = [
            "AlphaLoop Order Ticket",
            "symbol: \(draft.symbol)",
            "side: \(isShort ? "sell" : "buy")",
            "order_type: \(isLimit ? "limit" : "market")",
            "price: \(String(format: "%.6f", entryPrice))",
            "qty: \(formatQty(plan.qty))",
            "stop_loss: \(parsedSL ?? effectiveSL > 0 ? String(format: "%.6f", parsedSL ?? effectiveSL) : "—")",
            "take_profit: \(parsedTP.map { String(format: "%.6f", $0) } ?? "—")",
        ]
        if isLiveChannel { lines.append("provider: \(provider)") }
        return lines.joined(separator: "\n")
    }

    private func formatQty(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.0f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.4f", value)
    }

    private static func inputString(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.2f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }
}

private struct OptionalIdentifierModifier: ViewModifier {
    let id: String?
    func body(content: Content) -> some View {
        if let id {
            content.accessibilityIdentifier(id)
        } else {
            content
        }
    }
}

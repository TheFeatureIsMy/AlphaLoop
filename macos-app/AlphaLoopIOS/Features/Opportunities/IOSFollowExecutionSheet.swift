import SwiftUI
import UIKit

/// Production-grade Smart Follow & Risk-Sized Execution Sheet.
/// Replaces default SwiftUI Form with bespoke tactile pill selectors, live R:R preview, and sticky frosted CTA dock.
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

    private var sideAccent: Color {
        isShort ? env.gainDownColor : env.gainUpColor
    }

    var body: some View {
        NavigationStack {
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: IOSSpacing.md) {
                    // 1. Asset Header + Long/Short Tactile Pill Switch
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSAssetGlyph(symbol: draft.symbol, size: 40)
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 6) {
                                    Text(draft.symbol)
                                        .font(IOSTheme.cardTitle)
                                        .foregroundStyle(IOSTheme.text)
                                    IOSBadge(text: draft.market.uppercased(), color: IOSTheme.info)
                                }
                                Text("\(draft.sourceTag) · \(L10n.zh("置信度", en: "Conf")) \(draft.confidencePct)%")
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                            Spacer()
                            IOSBadge(
                                text: isLiveChannel ? "LIVE" : "PAPER",
                                color: isLiveChannel ? IOSTheme.riskDanger : IOSTheme.paperAccent
                            )
                        }

                        // Buy Long / Sell Short segmented capsule
                        HStack(spacing: 6) {
                            directionPill(title: L10n.IOS.long, active: !isShort, color: env.gainUpColor) {
                                isShort = false
                            }
                            directionPill(title: L10n.IOS.short, active: isShort, color: env.gainDownColor) {
                                isShort = true
                            }
                        }

                        if isLiveChannel {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 6) {
                                    ForEach(liveProviders, id: \.self) { item in
                                        let active = provider == item
                                        Button {
                                            IOSHaptics.selection()
                                            provider = item
                                        } label: {
                                            Text(item.uppercased())
                                                .font(IOSTheme.monoLabel)
                                                .padding(.horizontal, 12)
                                                .frame(height: 32)
                                                .background(active ? env.accountMode.accentColor.opacity(0.18) : IOSTheme.surface, in: Capsule())
                                                .foregroundStyle(active ? env.accountMode.accentColor : IOSTheme.textSecondary)
                                                .overlay(Capsule().stroke(active ? env.accountMode.accentColor.opacity(0.45) : IOSTheme.hairline, lineWidth: 0.75))
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                            }
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // 2. Price / SL / TP & Order Type Card
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        HStack(spacing: 6) {
                            orderTypePill(title: L10n.IOS.marketOrder, active: !isLimit) { isLimit = false }
                            orderTypePill(title: L10n.IOS.limitOrder, active: isLimit) { isLimit = true }
                        }

                        numericField(
                            label: isLimit ? L10n.IOS.limitOrder : L10n.IOS.price,
                            placeholder: "0.00",
                            text: $priceText,
                            accent: IOSTheme.text,
                            id: "follow-price-field"
                        )

                        HStack(spacing: IOSSpacing.xs) {
                            numericField(
                                label: "\(L10n.IOS.stopLoss) (SL)",
                                placeholder: "SL",
                                text: $stopLossText,
                                accent: IOSTheme.riskDanger,
                                id: "follow-sl-field"
                            )
                            numericField(
                                label: "\(L10n.IOS.takeProfit) (TP)",
                                placeholder: "TP",
                                text: $takeProfitText,
                                accent: env.gainUpColor,
                                id: nil
                            )
                        }

                        // Risk % Interactive Pills
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(L10n.IOS.riskPctLabel)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                                Spacer()
                                Text(IOSTheme.formatUSD(plan.riskBudget))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(env.accountMode.accentColor)
                            }
                            HStack(spacing: 6) {
                                ForEach([0.5, 1.0, 1.5, 2.0], id: \.self) { pct in
                                    let active = abs(riskPct - pct) < 0.01
                                    Button {
                                        IOSHaptics.selection()
                                        riskPct = pct
                                    } label: {
                                        Text(String(format: "%.1f%%", pct))
                                            .font(IOSTheme.monoLabel)
                                            .frame(maxWidth: .infinity, minHeight: 34)
                                            .background(active ? env.accountMode.accentColor.opacity(0.18) : IOSTheme.surface, in: Capsule())
                                            .foregroundStyle(active ? env.accountMode.accentColor : IOSTheme.textSecondary)
                                            .overlay(Capsule().stroke(active ? env.accountMode.accentColor.opacity(0.45) : IOSTheme.hairline, lineWidth: 0.75))
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                        }

                        // Leverage Pills
                        if isAShare {
                            HStack {
                                Text(L10n.IOS.leverage)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                                Spacer()
                                Text(L10n.zh("1× · A 股现货无杠杆", en: "1× · A-share Cash"))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        } else {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(L10n.IOS.leverage)
                                        .font(IOSTheme.captionText)
                                        .foregroundStyle(IOSTheme.textSecondary)
                                    Spacer()
                                    Text(String(format: "%.0f×", leverage))
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.text)
                                }
                                HStack(spacing: 6) {
                                    ForEach([1.0, 2.0, 3.0, 5.0, 10.0], id: \.self) { lev in
                                        let active = abs(leverage - lev) < 0.01
                                        Button {
                                            IOSHaptics.selection()
                                            leverage = lev
                                        } label: {
                                            Text(String(format: "%.0f×", lev))
                                                .font(IOSTheme.monoLabel)
                                                .frame(maxWidth: .infinity, minHeight: 34)
                                                .background(active ? IOSTheme.surfaceElevated : IOSTheme.surface, in: Capsule())
                                                .foregroundStyle(active ? IOSTheme.text : IOSTheme.textMuted)
                                                .overlay(Capsule().stroke(active ? IOSTheme.border : IOSTheme.hairline, lineWidth: 0.75))
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                            }
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // 3. Live Position Sizing & Risk/Reward Preview
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        HStack {
                            Text(L10n.zh("风控定仓预览", en: "Sizing Preview"))
                                .font(IOSTheme.sectionTitle)
                                .foregroundStyle(IOSTheme.text)
                            Spacer()
                            Text("\(L10n.zh("止损距", en: "SL")) \(String(format: "%.2f%%", plan.stopDistancePct))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.riskDanger)
                        }

                        HStack(spacing: IOSSpacing.xs) {
                            compactMetric(L10n.IOS.quantity, formatQty(plan.qty))
                            compactMetric(L10n.IOS.positionValue, IOSTheme.formatUSD(plan.notional))
                            compactMetric(L10n.IOS.marginMode, IOSTheme.formatUSD(plan.margin))
                        }

                        if entryPrice > 0 {
                            IOSRiskRewardBar(
                                entry: entryPrice,
                                stopLoss: effectiveSL,
                                takeProfit: parsedTP,
                                upColor: env.gainUpColor
                            )
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // 4. Signal Thesis Digest
                    VStack(alignment: .leading, spacing: 6) {
                        Text(L10n.IOS.signalThesis)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                        Text(draft.thesis)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(draft.invalidationNote)
                            .font(.system(size: 11))
                            .foregroundStyle(IOSTheme.warning)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    if let errorMsg, !errorMsg.isEmpty {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }

                    if isLiveChannel && isAShare {
                        HStack(spacing: IOSSpacing.xs) {
                            Button {
                                copyTicketToPasteboard()
                            } label: {
                                Label(L10n.IOS.copyTicket, systemImage: "doc.on.doc")
                            }
                            .buttonStyle(.iosSecondary(tint: env.accountMode.accentColor))

                            if let sid = draft.signalId, !sid.isEmpty {
                                Button {
                                    Task { await pushServerTicket(sid) }
                                } label: {
                                    Label(L10n.IOS.pushTicket, systemImage: "paperplane")
                                }
                                .buttonStyle(.iosSecondary(tint: env.accountMode.accentColor))
                                .disabled(isSubmitting)
                            }
                        }
                    }
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.top, IOSSpacing.xs)
                .padding(.bottom, 96)
            }
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 0) {
                    IOSHairlineDivider()
                    Button {
                        if isLiveChannel {
                            showLiveConfirm = true
                        } else {
                            Task { await submitOrder(forcePaper: false) }
                        }
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if isSubmitting { ProgressView().tint(IOSTheme.onAccent) }
                            Text(
                                isSubmitting
                                    ? L10n.IOS.loading
                                    : (isLiveChannel ? "\(L10n.IOS.confirmLiveOrder) · LIVE" : "\(L10n.IOS.placeOrder) · \(draft.symbol)")
                            )
                            .font(IOSTheme.cardTitle)
                        }
                        .foregroundStyle(isLiveChannel ? Color.white : IOSTheme.onAccent)
                        .frame(maxWidth: .infinity)
                        .frame(height: 50)
                        .background(
                            (isLiveChannel ? IOSTheme.riskDanger : sideAccent).opacity(canSubmit ? 1.0 : 0.38),
                            in: Capsule()
                        )
                    }
                    .buttonStyle(.iosCardPress)
                    .disabled(!canSubmit)
                    .accessibilityIdentifier("follow-submit-button")
                    .padding(.horizontal, IOSSpacing.md)
                    .padding(.vertical, IOSSpacing.sm)
                }
                .background(.ultraThinMaterial)
            }
            .background(Color.clear)
            .navigationTitle(L10n.IOS.followSheetTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.close) { env.dismissSheet() }
                        .font(IOSTheme.bodyStrong)
                        .accessibilityIdentifier("follow-sheet-close")
                }
            }
            .task {
                await loadAccountAndReference()
            }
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

    private func directionPill(title: String, active: Bool, color: Color, action: @escaping () -> Void) -> some View {
        Button {
            IOSHaptics.selection()
            action()
        } label: {
            Text(title)
                .font(IOSTheme.bodyStrong)
                .frame(maxWidth: .infinity, minHeight: 38)
                .background(active ? color.opacity(0.20) : IOSTheme.surface, in: Capsule())
                .foregroundStyle(active ? color : IOSTheme.textSecondary)
                .overlay(Capsule().stroke(active ? color.opacity(0.55) : IOSTheme.hairline, lineWidth: 0.75))
        }
        .buttonStyle(.plain)
    }

    private func orderTypePill(title: String, active: Bool, action: @escaping () -> Void) -> some View {
        Button {
            IOSHaptics.selection()
            action()
        } label: {
            Text(title)
                .font(IOSTheme.captionText)
                .fontWeight(.semibold)
                .frame(maxWidth: .infinity, minHeight: 32)
                .background(active ? IOSTheme.surfaceElevated : Color.clear, in: Capsule())
                .foregroundStyle(active ? IOSTheme.text : IOSTheme.textMuted)
                .overlay(Capsule().stroke(active ? IOSTheme.border : IOSTheme.hairline, lineWidth: 0.5))
        }
        .buttonStyle(.plain)
    }

    private func numericField(label: String, placeholder: String, text: Binding<String>, accent: Color, id: String?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 10.5, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            TextField(placeholder, text: text)
                .keyboardType(.decimalPad)
                .font(IOSTheme.monoMetric)
                .foregroundStyle(accent)
                .padding(.horizontal, IOSSpacing.sm)
                .frame(height: 42)
                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        .stroke(IOSTheme.hairline, lineWidth: 0.75)
                )
                .modifier(OptionalIdentifierModifier(id: id))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func compactMetric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(IOSTheme.mono)
                .monospacedDigit()
                .foregroundStyle(IOSTheme.text)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(IOSSpacing.xs)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }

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
            case .success:
                break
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
        return String(format: "%.6f", value)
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

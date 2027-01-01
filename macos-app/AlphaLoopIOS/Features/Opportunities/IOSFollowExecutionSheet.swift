import SwiftUI
import UIKit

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

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack(spacing: IOSSpacing.xs) {
                        Text(draft.symbol)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(text: draft.market.uppercased(), color: IOSTheme.info)
                        Spacer()
                        IOSBadge(text: env.accountMode.codeLabel, color: env.accountMode.accentColor)
                        if isLiveChannel {
                            IOSBadge(text: "LIVE", color: IOSTheme.riskDanger)
                        }
                    }

                    Picker(L10n.IOS.side, selection: $isShort) {
                        Text(L10n.IOS.long).tag(false)
                        Text(L10n.IOS.short).tag(true)
                    }
                    .pickerStyle(.segmented)

                    if isLiveChannel {
                        Picker(L10n.IOS.brokerChannel, selection: $provider) {
                            ForEach(liveProviders, id: \.self) { item in
                                Text(item.uppercased()).tag(item)
                            }
                        }
                    }
                } header: {
                    Text(L10n.IOS.followSheetTitle)
                }

                Section(L10n.IOS.orderType) {
                    Picker(L10n.IOS.orderType, selection: $isLimit) {
                        Text(L10n.IOS.marketOrder).tag(false)
                        Text(L10n.IOS.limitOrder).tag(true)
                    }
                    .pickerStyle(.segmented)

                    TextField(isLimit ? L10n.IOS.limitOrder : L10n.IOS.price, text: $priceText)
                        .keyboardType(.decimalPad)
                        .font(IOSTheme.monoMetric)
                        .accessibilityIdentifier("follow-price-field")

                    TextField("\(L10n.IOS.stopLoss) (SL)", text: $stopLossText)
                        .keyboardType(.decimalPad)
                        .font(IOSTheme.mono)
                        .accessibilityIdentifier("follow-sl-field")

                    TextField("\(L10n.IOS.takeProfit) (TP)", text: $takeProfitText)
                        .keyboardType(.decimalPad)
                        .font(IOSTheme.mono)

                    Picker(L10n.IOS.riskPctLabel, selection: $riskPct) {
                        Text("0.5%").tag(0.5)
                        Text("1.0%").tag(1.0)
                        Text("1.5%").tag(1.5)
                        Text("2.0%").tag(2.0)
                    }

                    if isAShare {
                        HStack {
                            Text(L10n.IOS.leverage)
                            Spacer()
                            Text("1x · A股现货固定无杠杆")
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    } else {
                        Picker(L10n.IOS.leverage, selection: $leverage) {
                            ForEach([1.0, 2.0, 3.0, 5.0, 10.0], id: \.self) { lev in
                                Text(String(format: "%.0fx", lev)).tag(lev)
                            }
                        }
                    }
                }

                Section(L10n.zh("风控定仓预览", en: "Position Sizing Preview")) {
                    previewRow("R 风险预算", IOSTheme.formatUSD(plan.riskBudget), color: IOSTheme.accent)
                    previewRow(L10n.IOS.quantity, formatQty(plan.qty), color: IOSTheme.text)
                    previewRow(L10n.IOS.positionValue, IOSTheme.formatUSD(plan.notional), color: IOSTheme.text)
                    previewRow(L10n.IOS.marginMode, IOSTheme.formatUSD(plan.margin), color: IOSTheme.textSecondary)
                    previewRow(L10n.zh("止损距离", en: "Stop Distance"), String(format: "%.2f%%", plan.stopDistancePct), color: IOSTheme.riskDanger)
                    previewRow("R:R", plan.rewardRiskRatio.map { String(format: "%.2f", $0) } ?? "—", color: env.gainUpColor)
                    if isAShare {
                        Text(L10n.zh("A 股按 100 股整手向下取整；现金账户需足额保证金。", en: "A-shares round down to 100-share lots; cash account requires full notional."))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                Section(L10n.IOS.signalThesis) {
                    Text(draft.thesis)
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !draft.evidenceTags.isEmpty {
                        FlowTagRow(tags: draft.evidenceTags)
                    }
                    Text(draft.invalidationNote)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if let errorMsg, !errorMsg.isEmpty {
                    Section {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }
                }

                if isLiveChannel && isAShare {
                    Section(L10n.IOS.copyTicket) {
                        Button {
                            copyTicketToPasteboard()
                        } label: {
                            Label(L10n.IOS.copyTicket, systemImage: "doc.on.doc")
                                .font(IOSTheme.bodyStrong)
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }
                        .buttonStyle(.iosSecondary(tint: IOSTheme.accent))

                        if let sid = draft.signalId, !sid.isEmpty {
                            Button {
                                Task { await pushServerTicket(sid) }
                            } label: {
                                Label(L10n.IOS.pushTicket, systemImage: "paperplane")
                                    .font(IOSTheme.bodyStrong)
                                    .frame(maxWidth: .infinity, minHeight: 44)
                            }
                            .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                            .disabled(isSubmitting)
                        }

                        Text(L10n.zh("A 股可一键复制/推送结构化挂单参数到券商或交易终端执行。", en: "Copy or push structured A-share order parameters to your broker terminal."))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                Section {
                    Button {
                        if isLiveChannel {
                            showLiveConfirm = true
                        } else {
                            Task { await submitOrder(forcePaper: false) }
                        }
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if isSubmitting { ProgressView().tint(IOSTheme.onAccent) }
                            Text(isSubmitting ? L10n.IOS.loading : (isLiveChannel ? "\(L10n.IOS.confirmLiveOrder) · LIVE" : L10n.IOS.placeOrder))
                                .font(IOSTheme.bodyStrong)
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.iosPrimary(tint: isLiveChannel ? IOSTheme.riskDanger : IOSTheme.accent, foreground: isLiveChannel ? IOSTheme.text : IOSTheme.onAccent))
                    .disabled(!canSubmit)
                    .accessibilityIdentifier("follow-submit-button")
                }
                .listRowBackground(Color.clear)
            }
            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .tint(env.accountMode.accentColor)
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

    private var liveProviders: [String] {
        var list = ["okx", "alpaca", "longport", "futu", "qmt_bridge"]
        if !list.contains(provider) { list.insert(provider, at: 0) }
        return list
    }

    private func previewRow(_ label: String, _ value: String, color: Color) -> some View {
        HStack {
            Text(label)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Text(value)
                .font(IOSTheme.monoMetric)
                .foregroundStyle(color)
                .monospacedDigit()
        }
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

private struct FlowTagRow: View {
    let tags: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
            ForEach(tags, id: \.self) { tag in
                Text("• \(tag)")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.accent)
            }
        }
    }
}

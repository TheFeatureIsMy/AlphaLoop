import SwiftUI
import UIKit

/// Unified Smart Copy-Execution Sheet (智能跟单融合抽屉):
/// - Transparent Trigger Thesis, Evidence Tags & Invalidation Rule
/// - Market-Adaptive Leverage (Crypto 1x..20x Isolated/Cross) & US Margin (Cash 1x / Reg-T 2x / Day-Trade 4x)
/// - Adjustable Position Size (R-Multiple) & Editable Stop-Loss / Take-Profit with live R:R & Liquidation calc
/// - Seamless A-Share Order Ticket Push + Clipboard Copy + Paper Tracking Loop when in Live mode
struct IOSFollowExecutionSheet: View {
    @Bindable var env: IOSAppEnvironment
    let draft: IOSFollowDraft

    @Environment(\.dismiss) private var dismiss

    @State private var accountEquity: Double = 100_000.0
    @State private var referencePrice: Double = 0.0
    @State private var stopLossPrice: Double = 0.0
    @State private var takeProfitPrice: Double = 0.0
    @State private var riskR: Double = 1.0 // 0.5R, 1.0R, 1.5R, 2.0R

    // Crypto Leverage & US Margin Controls
    @State private var cryptoLeverage: Double = 3.0
    @State private var cryptoMarginMode: String = "isolated" // isolated | cross
    @State private var usMarginMode: String = "reg_t_2x" // cash | reg_t_2x | day_trade_4x
    @State private var aShareMarginRef: Bool = false

    @State private var loadingQuote = false
    @State private var submitting = false
    @State private var statusMsg: String?
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }
    private var isShort: Bool { draft.side.lowercased() == "sell" || draft.side.lowercased() == "short" }
    private var isAShare: Bool { draft.market == "a_share" }
    private var isUS: Bool { draft.market == "us_stock" }
    private var isCrypto: Bool { draft.market == "crypto" }
    private var currencySymbol: String { isAShare ? "¥" : (draft.market == "hk_stock" ? "HK$" : "$") }

    private var effectiveLeverage: Double {
        if isCrypto { return cryptoLeverage }
        if isUS {
            switch usMarginMode {
            case "day_trade_4x": return 4.0
            case "reg_t_2x": return 2.0
            default: return 1.0
            }
        }
        return aShareMarginRef ? 1.5 : 1.0
    }

    private var effectiveMarginMode: String {
        if isCrypto { return cryptoLeverage > 1 ? cryptoMarginMode : "cash" }
        if isUS { return usMarginMode }
        return "cash"
    }

    private var riskBudgetUSD: Double {
        max(50.0, accountEquity * 0.01 * riskR)
    }

    private var stopDistancePct: Double {
        guard referencePrice > 0, stopLossPrice > 0 else { return 0.03 }
        return max(0.004, abs(referencePrice - stopLossPrice) / referencePrice)
    }

    private var computedNotional: Double {
        let byRisk = riskBudgetUSD / stopDistancePct
        let maxCap = accountEquity * 0.35 * effectiveLeverage
        return min(byRisk, maxCap)
    }

    private var computedQty: Double {
        guard referencePrice > 0 else { return 1.0 }
        let raw = computedNotional / referencePrice
        if isAShare || draft.market == "hk_stock" {
            let lots = max(1, Int(floor(raw / 100.0)))
            return Double(lots * 100)
        }
        if isUS {
            return max(1.0, floor(raw))
        }
        return (raw * 10000).rounded() / 10000
    }

    private var requiredMargin: Double {
        let actualNotional = referencePrice > 0 ? computedQty * referencePrice : computedNotional
        return actualNotional / max(1.0, effectiveLeverage)
    }

    private var rewardRiskRatio: Double {
        guard referencePrice > 0, stopLossPrice > 0, takeProfitPrice > 0 else { return 2.0 }
        let risk = max(0.0001, abs(referencePrice - stopLossPrice))
        let reward = max(0.0001, abs(takeProfitPrice - referencePrice))
        return reward / risk
    }

    private var estTakeProfitAmount: Double {
        guard referencePrice > 0, takeProfitPrice > 0 else { return riskBudgetUSD * 2.0 }
        return abs(takeProfitPrice - referencePrice) * computedQty
    }

    private var estLiquidationPrice: Double? {
        guard referencePrice > 0, effectiveLeverage > 1.0 else { return nil }
        if isShort {
            return referencePrice * (1.0 + 0.9 / effectiveLeverage)
        }
        return max(0, referencePrice * (1.0 - 0.9 / effectiveLeverage))
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        thesisCard
                        leverageOrMarginCard
                        positionAndSLTPAdjustCard

                        if let statusMsg {
                            Text(statusMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.5), padding: 11)
                        }
                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.5), padding: 11)
                        }

                        actionButtonsSection
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 32)
                }
            }
            .navigationTitle("\(draft.symbol) · 自定义跟单")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                }
            }
            .task {
                await hydrateLivePricing()
            }
        }
    }

    // MARK: - 1. Transparent Trigger Thesis & Evidence

    private var thesisCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                ObsidianPill(text: draft.sourceTag, color: IOSTheme.info)
                Spacer()
                ObsidianPill(
                    text: "\(isShort ? "做空" : "做多") · 置信度 \(draft.confidencePct)%",
                    color: isShort ? IOSTheme.bear : IOSTheme.bull
                )
            }

            Text(draft.thesis)
                .font(.system(size: 12.5))
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)

            if !draft.evidenceTags.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(draft.evidenceTags, id: \.self) { tag in
                            Text(tag)
                                .font(.system(size: 10, weight: .bold))
                                .padding(.horizontal, 8)
                                .padding(.vertical, 4)
                                .background(IOSTheme.bull.opacity(0.14))
                                .foregroundStyle(IOSTheme.bull)
                                .clipShape(RoundedRectangle(cornerRadius: 6))
                        }
                    }
                }
            }

            Text("失效条件：\(draft.invalidationNote)")
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.bear.opacity(0.9))
        }
        .iosCard(padding: 13)
    }

    // MARK: - 2. Market-Adaptive Leverage / US Margin / A-Share Lot Card

    private var leverageOrMarginCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                HStack(spacing: 6) {
                    ALVectorIcon(kind: isAShare ? .orderTicket : .leverageBolt, size: 14, color: env.accountMode.accentColor)
                    IOSSectionLabel(text: isCrypto ? "Crypto 合约倍数与保证金" : isUS ? "美股融资倍数 (Alpaca / IBKR)" : "A 股 T+1 申报与手数")
                }
                Spacer()
                ObsidianPill(
                    text: isCrypto
                        ? (cryptoLeverage <= 1 ? "现货 1x" : "\(Int(cryptoLeverage))x \(cryptoMarginMode == "cross" ? "全仓" : "逐仓")")
                        : isUS
                        ? "\(Int(effectiveLeverage))x 购买力"
                        : "100 股/手",
                    color: effectiveLeverage >= 10 ? IOSTheme.bear : env.accountMode.accentColor
                )
            }

            if isCrypto {
                HStack(spacing: 6) {
                    ForEach([1.0, 2.0, 3.0, 5.0, 10.0, 20.0], id: \.self) { lv in
                        let selected = cryptoLeverage == lv
                        Button(lv == 1 ? "现货" : "\(Int(lv))x") {
                            IOSHaptics.selection()
                            cryptoLeverage = lv
                        }
                        .font(.system(size: 11, weight: .heavy, design: .monospaced))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 7)
                        .background(selected ? (lv >= 10 ? IOSTheme.bear.opacity(0.24) : env.accountMode.accentColor.opacity(0.22)) : IOSTheme.surface)
                        .foregroundStyle(selected ? (lv >= 10 ? IOSTheme.bear : env.accountMode.accentColor) : IOSTheme.textSecondary)
                        .overlay(
                            RoundedRectangle(cornerRadius: 8)
                                .stroke(selected ? (lv >= 10 ? IOSTheme.bear : env.accountMode.accentColor) : IOSTheme.border, lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                }
                if cryptoLeverage > 1 {
                    Picker("保证金模式", selection: $cryptoMarginMode) {
                        Text("逐仓 Isolated").tag("isolated")
                        Text("全仓 Cross").tag("cross")
                    }
                    .pickerStyle(.segmented)
                }
            } else if isUS {
                HStack(spacing: 6) {
                    usMarginChip(id: "cash", label: "现金 1x", highRisk: false)
                    usMarginChip(id: "reg_t_2x", label: "隔夜融资 2x", highRisk: false)
                    usMarginChip(id: "day_trade_4x", label: "日内融资 4x", highRisk: true)
                }
            } else if isAShare {
                Toggle("两融标的 1.5x 参考测算（实盘仍以券商权限为准）", isOn: $aShareMarginRef)
                    .font(.system(size: 12))
                    .tint(IOSTheme.accent)
            }

            HStack {
                Text("占用保证金：\(currencySymbol)\(String(format: "%.0f", requiredMargin))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .monospacedDigit()
                Spacer()
                if let liq = estLiquidationPrice {
                    Text("预估强平：\(currencySymbol)\(IOSTheme.formatPrice(liq))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.bear)
                        .monospacedDigit()
                } else {
                    Text("无强平风险")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.bull)
                }
            }
        }
        .iosCard(accentBorder: env.accountMode.accentColor.opacity(0.35), padding: 13)
    }

    private func usMarginChip(id: String, label: String, highRisk: Bool) -> some View {
        let selected = usMarginMode == id
        let accent = highRisk ? IOSTheme.warning : IOSTheme.info
        return Button(label) {
            IOSHaptics.selection()
            usMarginMode = id
        }
        .font(.system(size: 11, weight: .bold))
        .frame(maxWidth: .infinity)
        .padding(.vertical, 8)
        .background(selected ? accent.opacity(0.22) : IOSTheme.surface)
        .foregroundStyle(selected ? accent : IOSTheme.textSecondary)
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(selected ? accent : IOSTheme.border, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }

    // MARK: - 3. Adjustable Position Size (R) + Editable Stop-Loss / Take-Profit

    private var positionAndSLTPAdjustCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "仓位与止盈止损微调")
                Spacer()
                if loadingQuote {
                    ProgressView().scaleEffect(0.7).tint(IOSTheme.accent)
                } else if referencePrice > 0 {
                    Text("参考价 \(currencySymbol)\(IOSTheme.formatPrice(referencePrice))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.platinum)
                        .monospacedDigit()
                }
            }

            HStack(spacing: 6) {
                ForEach([0.5, 1.0, 1.5, 2.0], id: \.self) { r in
                    let selected = riskR == r
                    Button(r == 1.0 ? "1.0R 推荐" : "\(String(format: "%.1f", r))R") {
                        IOSHaptics.selection()
                        riskR = r
                    }
                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 7)
                    .background(selected ? env.accountMode.accentColor.opacity(0.22) : IOSTheme.surface)
                    .foregroundStyle(selected ? env.accountMode.accentColor : IOSTheme.textSecondary)
                    .overlay(
                        RoundedRectangle(cornerRadius: 8)
                            .stroke(selected ? env.accountMode.accentColor : IOSTheme.border, lineWidth: 1)
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }

            HStack(spacing: 8) {
                priceStepperBox(
                    title: "止损 SL（可微调）",
                    value: stopLossPrice,
                    color: IOSTheme.bear,
                    onStep: { delta in
                        IOSHaptics.selection()
                        let step = max(referencePrice * 0.006, 0.01)
                        stopLossPrice = max(0.0001, stopLossPrice + delta * step)
                    }
                )
                priceStepperBox(
                    title: "止盈 TP（可微调）",
                    value: takeProfitPrice,
                    color: IOSTheme.bull,
                    onStep: { delta in
                        IOSHaptics.selection()
                        let step = max(referencePrice * 0.010, 0.01)
                        takeProfitPrice = max(0.0001, takeProfitPrice + delta * step)
                    }
                )
            }

            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("建议数量")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                    Text(isAShare ? "\(Int(computedQty)) 股（\(Int(computedQty / 100)) 手）" : String(format: "%.4g", computedQty))
                        .font(.system(size: 13, weight: .heavy, design: .monospaced))
                        .foregroundStyle(IOSTheme.platinum)
                        .monospacedDigit()
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    Text(String(format: "盈亏比 1 : %.2f", rewardRiskRatio))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.accent)
                    Text("止盈预计 +\(currencySymbol)\(String(format: "%.0f", estTakeProfitAmount))")
                        .font(.system(size: 12, weight: .bold, design: .monospaced))
                        .foregroundStyle(IOSTheme.bull)
                        .monospacedDigit()
                }
            }
            .padding(.top, 4)
        }
        .iosCard(padding: 13)
    }

    private func priceStepperBox(
        title: String,
        value: Double,
        color: Color,
        onStep: @escaping (Double) -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(IOSTheme.monoLabel)
                .foregroundStyle(IOSTheme.textMuted)
            HStack {
                Button { onStep(-1) } label: {
                    Image(systemName: "minus")
                        .font(.system(size: 11, weight: .bold))
                        .frame(width: 26, height: 26)
                        .background(IOSTheme.surfaceElevated)
                        .foregroundStyle(IOSTheme.text)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
                Spacer()
                Text(value > 0 ? "\(currencySymbol)\(IOSTheme.formatPrice(value))" : "—")
                    .font(.system(size: 12, weight: .heavy, design: .monospaced))
                    .foregroundStyle(color)
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)
                Spacer()
                Button { onStep(1) } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 11, weight: .bold))
                        .frame(width: 26, height: 26)
                        .background(IOSTheme.surfaceElevated)
                        .foregroundStyle(IOSTheme.text)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }
            }
        }
        .padding(9)
        .frame(maxWidth: .infinity)
        .background(IOSTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }

    // MARK: - 4. Unified Fusion Action Buttons (Auto API vs A-Share Order Ticket Loop)

    private var actionButtonsSection: some View {
        VStack(spacing: 9) {
            if isAShare && env.accountMode == .live {
                Button {
                    Task { await pushAndCopyAShareTicket() }
                } label: {
                    HStack(spacing: 6) {
                        if submitting { ProgressView().scaleEffect(0.75).tint(IOSTheme.onAccent) }
                        ALVectorIcon(kind: .orderTicket, size: 14, color: IOSTheme.onAccent)
                        Text("一键推送 A 股挂单指令 + 复制参数")
                            .font(.system(size: 14, weight: .heavy))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 13)
                    .background(IOSTheme.accent)
                    .foregroundStyle(IOSTheme.onAccent)
                    .clipShape(RoundedRectangle(cornerRadius: 13))
                }
                .disabled(submitting)

                Button {
                    Task { await executeFollowOrder(forcePaperTracking: true) }
                } label: {
                    Text("我已在券商挂单 · 纳入 AlphaLoop 跟踪止损")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(IOSTheme.bull.opacity(0.18))
                        .foregroundStyle(IOSTheme.bull)
                        .overlay(
                            RoundedRectangle(cornerRadius: 13)
                                .stroke(IOSTheme.bull.opacity(0.5), lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 13))
                }
                .disabled(submitting)
            } else {
                Button {
                    Task { await executeFollowOrder(forcePaperTracking: false) }
                } label: {
                    HStack(spacing: 6) {
                        if submitting { ProgressView().scaleEffect(0.75).tint(IOSTheme.onAccent) }
                        ALVectorIcon(kind: .leverageBolt, size: 14, color: IOSTheme.onAccent)
                        Text(env.accountMode == .live ? "Face ID 确认 · 实盘自动跟单" : "确认参数 · 模拟盘一键跟单")
                            .font(.system(size: 14, weight: .heavy))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 13)
                    .background(env.accountMode.accentColor)
                    .foregroundStyle(IOSTheme.onAccent)
                    .clipShape(RoundedRectangle(cornerRadius: 13))
                }
                .disabled(submitting)

                if isAShare {
                    Button {
                        Task { await pushAndCopyAShareTicket() }
                    } label: {
                        Text("顺手复制 / 推送 A 股实盘挂单参考单")
                            .font(.system(size: 12.5, weight: .bold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 11)
                            .background(IOSTheme.surfaceElevated)
                            .foregroundStyle(IOSTheme.accent)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                    }
                    .disabled(submitting)
                }
            }
        }
    }

    // MARK: - Live Hydration & Execution Handlers

    private func hydrateLivePricing() async {
        loadingQuote = true
        async let accTask = try? api.getPaperAccount()
        async let candleTask = try? api.getCandles(symbol: draft.symbol, timeframe: isAShare ? "1d" : "15m", limit: 5)

        if let acc = await accTask, acc.equity > 0 {
            accountEquity = acc.equity
        }
        if let explicit = draft.referencePrice, explicit > 0 {
            referencePrice = explicit
        } else if let latest = (await candleTask)?.last?.close, latest > 0 {
            referencePrice = latest
        }
        if referencePrice > 0 {
            stopLossPrice = draft.stopLoss ?? (isShort ? referencePrice * 1.03 : referencePrice * 0.97)
            takeProfitPrice = draft.takeProfit ?? (isShort ? referencePrice * 0.93 : referencePrice * 1.07)
        }
        loadingQuote = false
    }

    private func pushAndCopyAShareTicket() async {
        submitting = true
        errorMsg = nil
        statusMsg = nil
        IOSHaptics.mediumTap()

        let limitPx = referencePrice > 0 ? referencePrice * 1.001 : 0
        let copyText = """
        【AlphaLoop A股挂单指令】\(draft.symbol)
        方向：买入（T+1 仅做多）
        建议限价：¥\(IOSTheme.formatPrice(limitPx))
        建议数量：\(Int(computedQty)) 股（\(Int(computedQty / 100)) 手）
        止损参考：¥\(IOSTheme.formatPrice(stopLossPrice)) ｜ 止盈参考：¥\(IOSTheme.formatPrice(takeProfitPrice))
        依据：\(draft.thesis)
        """
        UIPasteboard.general.string = copyText

        if let sigId = draft.signalId {
            do {
                _ = try await api.pushSignalOrderTicketDetailed(id: sigId)
                statusMsg = "已推送 A 股挂单指令至通知渠道，并复制完整挂单参数到剪贴板。"
                IOSHaptics.orderSuccess()
            } catch {
                statusMsg = "已复制 A 股挂单参数到剪贴板（远端推送返回：\(error.localizedDescription)）。"
            }
        } else {
            statusMsg = "已复制 A 股挂单参数到剪贴板，可直接切到券商 App 填单；点击下方按钮纳入跟踪止损。"
            IOSHaptics.orderSuccess()
        }
        submitting = false
    }

    private func executeFollowOrder(forcePaperTracking: Bool) async {
        submitting = true
        errorMsg = nil
        statusMsg = nil

        let useLiveBroker = (env.accountMode == .live && !forcePaperTracking)
        if useLiveBroker && env.biometricLiveGate {
            switch await IOSBiometricGate.authenticate(reason: "验证 Face ID 以执行实盘跟单 \(draft.symbol)") {
            case .success:
                break
            case .failure(let err):
                errorMsg = err.localizedDescription
                submitting = false
                return
            }
        }

        do {
            let res = try await api.submitBrokerOrder(
                symbol: draft.symbol,
                side: isShort ? "sell" : "buy",
                qty: max(0.0001, computedQty),
                orderType: "market",
                limitPrice: nil,
                stopLoss: stopLossPrice > 0 ? stopLossPrice : nil,
                takeProfit: takeProfitPrice > 0 ? takeProfitPrice : nil,
                providerName: useLiveBroker ? nil : "paper",
                leverage: effectiveLeverage,
                marginMode: effectiveMarginMode
            )
            IOSHaptics.orderSuccess()
            statusMsg = forcePaperTracking
                ? "已纳入 AlphaLoop 跟踪持仓（单号 \(res.orderId ?? "OK")），触及 SL/TP 将自动提醒卖出。"
                : "跟单成功（\(useLiveBroker ? "实盘" : "模拟盘") · \(Int(effectiveLeverage))x · 单号 \(res.orderId ?? "OK")）"
            try? await Task.sleep(for: .milliseconds(900))
            dismiss()
        } catch {
            IOSHaptics.warning()
            errorMsg = "执行失败：\(error.localizedDescription)"
        }
        submitting = false
    }
}

import SwiftUI

struct IOSShieldView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var overview: RiskOverviewBFFResponse?
    @State private var rules: RiskRulesResponse?
    @State private var journal: IOSJournalOverviewResponse?
    @State private var marketCaps: [IOSMarketCapabilityItem] = []
    @State private var selectedTradeForTag: IOSJournalTradeItem?

    @State private var isLoading = false
    @State private var busy = false
    @State private var confirmBlock = false
    @State private var toastMsg: String?
    @State private var errorMsg: String?

    private var riskAPI: APIRiskBFF { APIRiskBFF(client: env.client) }
    private var emergencyAPI: APIEmergency { APIEmergency(client: env.client) }
    private var mobileAPI: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    private var isBlocked: Bool {
        overview?.activeLocks.contains { $0["lock"] == "manual_block" } ?? false
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        if let toastMsg {
                            Text(toastMsg)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 12)
                        }

                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
                        }

                        safetyCommandDeck

                        if let overview, !overview.guards.isEmpty {
                            guardsCard(overview)
                        }

                        if let rules {
                            rulesCompactCard(rules)
                        }

                        if !marketCaps.isEmpty {
                            marketCapabilitiesCard
                        }

                        journalSection
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .padding(.bottom, 100)
                }
                .refreshable { await loadAll() }
            }
            .navigationTitle("风控")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    if let overview {
                        let normal = overview.state.lowercased() == "normal" && !overview.emergencyLocked
                        ObsidianPill(
                            text: overview.emergencyLocked ? "急停锁定" : (normal ? "正常" : overview.state.uppercased()),
                            color: normal ? IOSTheme.bull : IOSTheme.bear
                        )
                    }
                }
            }
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
            .confirmationDialog("确认禁止新开仓？", isPresented: $confirmBlock, titleVisibility: .visible) {
                Button("Face ID / 确认禁止新开仓", role: .destructive) {
                    Task { await runBlockNewEntries() }
                }
                Button("取消", role: .cancel) {}
            } message: {
                Text("该锁会持久化到服务端，重启后依然生效，拦断所有直连券商与自动策略开仓。")
            }
            .sheet(item: $selectedTradeForTag) { trade in
                IOSJournalTagSheet(client: env.client, trade: trade) {
                    toastMsg = "已保存 \(trade.symbol) 复盘标签"
                    Task { await loadAll() }
                }
                .presentationDetents([.medium])
                .presentationDragIndicator(.visible)
            }
            .overlay {
                if busy {
                    ProgressView().padding(18).background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
                }
            }
        }
    }

    // MARK: - Header

    private var headerRow: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 2) {
                IOSSectionLabel(text: "Risk Firewall & Journal")
                Text("风控")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            if let overview {
                let normal = overview.state.lowercased() == "normal" && !overview.emergencyLocked
                ObsidianPill(
                    text: overview.emergencyLocked ? "EMERGENCY LOCK" : overview.state.uppercased(),
                    color: normal ? IOSTheme.bull : IOSTheme.bear
                )
            }
        }
    }

    // MARK: - Safety Command Deck (Block New Entries + Slide-to-Emergency-Stop)

    private var safetyCommandDeck: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                IOSSectionLabel(text: "安全护盾")
                Spacer()
                Text(isBlocked ? "已锁仓拦截" : "正常运行")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(isBlocked ? IOSTheme.bear : IOSTheme.bull)
            }

            if isBlocked {
                Button {
                    Task { await runUnblock() }
                } label: {
                    Label("Face ID 解除禁止新开仓", systemImage: "lock.open.fill")
                        .font(.system(size: 14, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(IOSTheme.bull.opacity(0.18))
                        .foregroundStyle(IOSTheme.bull)
                        .clipShape(RoundedRectangle(cornerRadius: 11))
                }
                .disabled(busy)
            } else {
                Button(role: .destructive) {
                    confirmBlock = true
                } label: {
                    Label("禁止新开仓", systemImage: "hand.raised.fill")
                        .font(.system(size: 14, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                        .background(IOSTheme.warning.opacity(0.16))
                        .foregroundStyle(IOSTheme.warning)
                        .overlay(
                            RoundedRectangle(cornerRadius: 11)
                                .stroke(IOSTheme.warning.opacity(0.45), lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 11))
                }
                .disabled(busy)
            }

            IOSSlideToEmergencyStopView(
                isLocked: overview?.emergencyLocked ?? false,
                isBusy: busy
            ) {
                Task { await runEmergencyStop() }
            }

            Text("禁止新开仓拦截后续入场；右滑全局急停将调用 /api/v2/emergency/stop 立即停止运行并落盘锁定。")
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textMuted)
        }
        .iosCard(accentBorder: (overview?.emergencyLocked == true ? IOSTheme.bear : IOSTheme.border).opacity(0.6))
    }

    // MARK: - Risk Guards

    private func guardsCard(_ overview: RiskOverviewBFFResponse) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            IOSSectionLabel(text: "Risk Budget Utilization")
            ForEach(overview.guards) { item in
                let usedRatio = min(max(1.0 - item.remainingPct, 0), 1)
                let barColor = usedRatio >= 0.8 ? IOSTheme.bear : (usedRatio >= 0.5 ? IOSTheme.warning : IOSTheme.bull)
                VStack(alignment: .leading, spacing: 5) {
                    HStack {
                        Text(item.label)
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        Text("剩余 \(Int((item.remainingPct * 100).rounded()))%")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(barColor)
                            .monospacedDigit()
                    }
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Capsule().fill(IOSTheme.surface)
                            Capsule()
                                .fill(barColor)
                                .frame(width: max(6, geo.size.width * usedRatio))
                        }
                    }
                    .frame(height: 6)
                }
            }
        }
        .iosCard()
    }

    private func rulesCompactCard(_ rules: RiskRulesResponse) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            IOSSectionLabel(text: "Active Guardrails")
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                rulePill("日亏上限", String(format: "%.1f%%", rules.dailyLossLimit))
                rulePill("最大回撤", String(format: "%.1f%%", rules.maxDrawdown))
                rulePill("连亏熔断", "\(rules.consecutiveLossesLimit) 笔")
                rulePill("Kill Switch", rules.killSwitch.active ? "已激活" : "待命")
            }
        }
        .iosCard()
    }

    private func rulePill(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
            Spacer()
            Text(value).font(IOSTheme.mono).foregroundStyle(IOSTheme.text).monospacedDigit()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 9)
        .background(IOSTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private var marketCapabilitiesCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            IOSSectionLabel(text: "多市场执行通道")
            ForEach(Array(marketCaps.enumerated()), id: \.element.id) { idx, cap in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(cap.label)
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Text(cap.modeLabel)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    ObsidianPill(
                        text: cap.activeMode == "auto_broker" ? "API 自动" : (cap.marketId == "a_share" ? "挂单闭环" : "信号推送"),
                        color: cap.activeMode == "auto_broker" ? IOSTheme.bull : IOSTheme.accent
                    )
                }
                .padding(.vertical, 6)
                if idx < marketCaps.count - 1 {
                    IOSHairlineDivider()
                }
            }
        }
        .iosCard(padding: 16)
    }

    // MARK: - Compact Trading Journal & Calendar Heatmap

    private var journalSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                IOSSectionLabel(text: "Daily Journal & PnL Heatmap")
                Spacer()
                if let summary = journal?.summary {
                    Text(String(format: "胜率 %.0f%% · %d 笔", summary.winRatePct, summary.closedTrades))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.accent)
                        .monospacedDigit()
                }
            }

            if let days = journal?.calendarPnl, !days.isEmpty {
                IOSDailyPnlBarChart(
                    days: days,
                    upColor: env.gainColor(for: 1),
                    downColor: env.gainColor(for: -1)
                )
                let recent = Array(days.suffix(21))
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6), count: 7), spacing: 6) {
                    ForEach(recent) { day in
                        let col = env.gainColor(for: day.pnlUsd)
                        VStack(spacing: 2) {
                            Text(String(day.date.suffix(2)))
                                .font(.system(size: 10, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            Text(day.pnlUsd == 0 ? "0" : (day.pnlUsd > 0 ? "+" : "-"))
                                .font(.system(size: 9, weight: .heavy, design: .monospaced))
                                .foregroundStyle(col)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                        .background(day.pnlUsd == 0 ? IOSTheme.surface : col.opacity(0.18))
                        .overlay(
                            RoundedRectangle(cornerRadius: 7)
                                .stroke(day.pnlUsd == 0 ? IOSTheme.border : col.opacity(0.4), lineWidth: 0.8)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                    }
                }
            }

            if let trades = journal?.trades, !trades.isEmpty {
                VStack(spacing: 8) {
                    ForEach(trades.prefix(8)) { trade in
                        Button {
                            selectedTradeForTag = trade
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack(spacing: 6) {
                                        Text(trade.symbol)
                                            .font(.system(size: 14, weight: .bold, design: .monospaced))
                                            .foregroundStyle(IOSTheme.text)
                                        if let tag = trade.setupTag, !tag.isEmpty {
                                            ObsidianPill(text: tag, color: IOSTheme.info)
                                        }
                                    }
                                    if !trade.mistakeTags.isEmpty {
                                        Text(trade.mistakeTags.joined(separator: " · "))
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.warning)
                                    } else {
                                        Text("轻点补充复盘标签")
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textMuted)
                                    }
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: 1) {
                                    Text(IOSTheme.formatUSD(trade.pnlUsd, signed: true))
                                        .font(IOSTheme.monoMetric)
                                        .foregroundStyle(env.gainColor(for: trade.pnlUsd))
                                        .monospacedDigit()
                                    Text(IOSTheme.formatPct(trade.pnlPct))
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(env.gainColor(for: trade.pnlPct))
                                        .monospacedDigit()
                                }
                            }
                            .padding(11)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                    }
                }
            } else {
                Text("暂无已平仓复盘记录。平仓结算后可在此快速打标签。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
        }
        .iosCard()
    }

    // MARK: - Actions

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let ovTask = try? riskAPI.getOverview()
        async let rulesTask = try? riskAPI.getRiskRules()
        async let journalTask = try? mobileAPI.getJournalOverview(accountMode: env.accountMode.rawValue)
        async let brokerTask = try? mobileAPI.getBrokerStatus()

        if let ov = await ovTask { overview = ov }
        if let rl = await rulesTask { rules = rl }
        if let jr = await journalTask { journal = jr }
        if let br = await brokerTask, let caps = br.marketCapabilities { marketCaps = caps }
        isLoading = false
    }

    private func runBlockNewEntries() async {
        if case .failure(let err) = await IOSBiometricGate.authenticate(reason: "验证身份以启用风控禁止新开仓") {
            errorMsg = err.localizedDescription
            return
        }
        busy = true
        errorMsg = nil
        do {
            _ = try await riskAPI.blockNewEntries(reason: "ios_shield_manual_block")
            toastMsg = "已持久化启用「禁止新开仓」"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func runUnblock() async {
        if case .failure(let err) = await IOSBiometricGate.authenticate(reason: "验证身份以解除禁止新开仓") {
            errorMsg = err.localizedDescription
            return
        }
        busy = true
        errorMsg = nil
        do {
            _ = try await riskAPI.unblock()
            toastMsg = "已解除「禁止新开仓」锁定"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func runEmergencyStop() async {
        IOSHaptics.emergencyImpact()
        if case .failure(let err) = await IOSBiometricGate.authenticate(reason: "验证 Face ID 以执行全局紧急停止") {
            errorMsg = err.localizedDescription
            return
        }
        busy = true
        errorMsg = nil
        do {
            _ = try await emergencyAPI.emergencyStop(reason: "ios_slide_emergency_stop")
            _ = try? await riskAPI.blockNewEntries(reason: "ios_slide_emergency_stop")
            toastMsg = "全局急停已触发，系统进入安全锁定状态"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }
}

// MARK: - Quick Mistake / Setup Tagging Sheet

private struct IOSJournalTagSheet: View {
    let client: LiveNetworkClient
    let trade: IOSJournalTradeItem
    let onSaved: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var setupTag: String = ""
    @State private var selectedMistakes: Set<String> = []
    @State private var notes: String = ""
    @State private var busy = false
    @State private var error: String?

    private let presetSetups = ["趋势突破", "回踩均线", "AI 共振", "异动反转", "网格套利"]
    private let presetMistakes = ["追高", "扛单", "过早止盈", "重仓", "违背纪律", "无计划开仓"]

    var body: some View {
        NavigationStack {
            Form {
                Section("策略形态 (Setup)") {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(presetSetups, id: \.self) { tag in
                                Button(tag) { setupTag = tag }
                                    .buttonStyle(.bordered)
                                    .tint(setupTag == tag ? IOSTheme.accent : IOSTheme.textMuted)
                            }
                        }
                    }
                    TextField("自定义 Setup 标签", text: $setupTag)
                }

                Section("常见失误复盘 (多选)") {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 84))], spacing: 8) {
                        ForEach(presetMistakes, id: \.self) { m in
                            let on = selectedMistakes.contains(m)
                            Button(m) {
                                if on { selectedMistakes.remove(m) } else { selectedMistakes.insert(m) }
                            }
                            .font(.system(size: 12, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 7)
                            .background(on ? IOSTheme.warning.opacity(0.22) : IOSTheme.surface)
                            .foregroundStyle(on ? IOSTheme.warning : IOSTheme.textSecondary)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                            .buttonStyle(.plain)
                        }
                    }
                }

                Section("复盘随笔") {
                    TextField("记录入场理由或改进点…", text: $notes, axis: .vertical)
                        .lineLimit(3...5)
                }

                if let error {
                    Section { Text(error).foregroundStyle(IOSTheme.bear).font(IOSTheme.mono) }
                }
            }
            .navigationTitle("复盘 · \(trade.symbol)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") { Task { await save() } }.disabled(busy)
                }
            }
            .onAppear {
                setupTag = trade.setupTag ?? ""
                selectedMistakes = Set(trade.mistakeTags)
                notes = trade.notes
            }
        }
    }

    private func save() async {
        busy = true
        error = nil
        do {
            try await IOSMobileAPI(client: client).upsertJournalTag(
                trade: trade,
                setupTag: setupTag.isEmpty ? nil : setupTag,
                mistakeTags: Array(selectedMistakes).sorted(),
                notes: notes
            )
            onSaved()
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }
}

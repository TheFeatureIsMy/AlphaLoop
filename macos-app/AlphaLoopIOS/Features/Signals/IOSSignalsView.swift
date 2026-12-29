import SwiftUI

struct IOSSignalsView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var segment = 0
    @State private var signals: [IOSMobileSignalItem] = []
    @State private var researchRuns: [IOSMobileResearchRun] = []
    @State private var alerts: [IOSMobileAlertRule] = []
    @State private var selectedReport: IOSMobileResearchRun?
    @State private var showCreateAlert = false
    @State private var showLaunchResearch = false
    @State private var isLoading = false
    @State private var toastMsg: String?
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        headerRow

                        Picker("情报类型", selection: $segment) {
                            Text("待审批 (\(signals.count))").tag(0)
                            Text("AI 研报 (\(researchRuns.count))").tag(1)
                            Text("价格告警 (\(alerts.count))").tag(2)
                        }
                        .pickerStyle(.segmented)

                        if let toastMsg {
                            Text(toastMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 12)
                        }

                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
                        }

                        if segment == 0 {
                            signalsList
                        } else if segment == 1 {
                            researchList
                        } else {
                            alertsList
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 10)
                    .padding(.bottom, 96)
                }
                .refreshable { await loadAll() }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task(id: env.apiBaseURL.absoluteString) { await loadAll() }
            .sheet(item: $selectedReport) { run in
                IOSResearchReaderSheet(run: run) {
                    selectedReport = nil
                    env.openQuickOrder(symbol: run.symbol)
                }
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
            }
            .sheet(isPresented: $showCreateAlert) {
                IOSCreateAlertSheet(client: env.client) { created in
                    alerts.insert(created, at: 0)
                    toastMsg = "已创建 \(created.symbol) 告警规则"
                    IOSHaptics.orderSuccess()
                }
                .presentationDetents([.medium])
                .presentationDragIndicator(.visible)
            }
            .sheet(isPresented: $showLaunchResearch) {
                IOSLaunchAIResearchSheet(client: env.client) { created in
                    researchRuns.insert(created, at: 0)
                    toastMsg = "已发起 \(created.symbol) V5 多智体研判（#\(created.id)）"
                    IOSHaptics.orderSuccess()
                }
                .presentationDetents([.medium])
                .presentationDragIndicator(.visible)
            }
        }
    }

    private var headerRow: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 2) {
                IOSSectionLabel(text: "Signals · AI Briefs · Alerts")
                Text("情报")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            if segment == 2 {
                Button {
                    showCreateAlert = true
                } label: {
                    Label("新建告警", systemImage: "plus")
                        .font(.system(size: 13, weight: .bold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(IOSTheme.accent)
                        .foregroundStyle(IOSTheme.onAccent)
                        .clipShape(Capsule())
                }
            } else if segment == 1 {
                Button {
                    IOSHaptics.lightTap()
                    showLaunchResearch = true
                } label: {
                    Label("发起研判", systemImage: "sparkles")
                        .font(.system(size: 13, weight: .bold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(IOSTheme.accent)
                        .foregroundStyle(IOSTheme.onAccent)
                        .clipShape(Capsule())
                }
            } else {
                Button {
                    Task { await loadAll() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(IOSTheme.accent)
                        .frame(width: 36, height: 36)
                        .background(IOSTheme.surface)
                        .clipShape(Circle())
                }
            }
        }
    }

    // MARK: - Action Queue (Signals)

    @ViewBuilder
    private var signalsList: some View {
        if signals.isEmpty && !isLoading {
            emptyState(
                icon: "sparkles",
                title: "暂无待审批信号",
                subtitle: "当全市场扫描器或 AI 多智体产出新机会时，会实时出现在这里供一键决策。"
            )
        } else {
            ForEach(signals) { sig in
                let isShort = sig.direction.lowercased() == "short" || sig.direction.lowercased() == "sell"
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Button {
                            env.inspectSymbol(sig.symbol)
                        } label: {
                            HStack(spacing: 5) {
                                Text(sig.symbol)
                                    .font(.system(size: 16, weight: .bold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.text)
                                Image(systemName: "chart.xyaxis.line")
                                    .font(.system(size: 11))
                                    .foregroundStyle(IOSTheme.accent)
                            }
                        }
                        .buttonStyle(.plain)
                        ObsidianPill(
                            text: isShort ? "做空 SHORT" : "做多 LONG",
                            color: isShort ? IOSTheme.bear : IOSTheme.bull
                        )
                        if let tf = sig.timeframe, !tf.isEmpty {
                            Text(tf).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
                        }
                        Spacer()
                        if let sc = sig.score {
                            Text(String(format: "%.0f分", sc))
                                .font(IOSTheme.monoMetric)
                                .foregroundStyle(IOSTheme.accent)
                                .monospacedDigit()
                        }
                    }

                    if let thesis = sig.thesis, !thesis.isEmpty {
                        Text(thesis)
                            .font(IOSTheme.bodyText)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .lineLimit(3)
                    }

                    HStack(spacing: 8) {
                        Button {
                            Task { await observePaper(sig) }
                        } label: {
                            Label("模拟跟踪", systemImage: "plus.circle.fill")
                                .font(.system(size: 12.5, weight: .bold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9)
                                .background(IOSTheme.accent.opacity(0.18))
                                .foregroundStyle(IOSTheme.accent)
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                        }

                        Button {
                            env.openQuickOrder(symbol: sig.symbol, side: isShort ? "sell" : "buy")
                        } label: {
                            Label("快捷下单", systemImage: "bolt.fill")
                                .font(.system(size: 12.5, weight: .bold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9)
                                .background(IOSTheme.surfaceElevated)
                                .foregroundStyle(IOSTheme.text)
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                        }

                        Button {
                            Task { await dismissSignal(sig) }
                        } label: {
                            Image(systemName: "archivebox")
                                .font(.system(size: 13, weight: .semibold))
                                .frame(width: 38, height: 36)
                                .background(IOSTheme.surface)
                                .foregroundStyle(IOSTheme.textMuted)
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                        }
                        .accessibilityLabel("归档忽略")
                    }
                }
                .iosCard()
            }
        }
    }

    // MARK: - AI Executive Briefs

    @ViewBuilder
    private var researchList: some View {
        if researchRuns.isEmpty && !isLoading {
            emptyState(
                icon: "doc.text.magnifyingglass",
                title: "暂无 AI 多智体研报",
                subtitle: "在 Web 投研台发起深度分析后，结论摘要会自动同步至此。"
            )
        } else {
            ForEach(researchRuns) { run in
                Button {
                    selectedReport = run
                } label: {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text(run.symbol)
                                .font(.system(size: 16, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            Spacer()
                            ObsidianPill(
                                text: (run.rating ?? run.status).uppercased(),
                                color: run.status == "completed" ? IOSTheme.bull : IOSTheme.warning
                            )
                        }
                        if let decision = run.finalDecision, !decision.isEmpty {
                            Text(decision)
                                .font(IOSTheme.bodyText)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .lineLimit(3)
                                .multilineTextAlignment(.leading)
                        }
                        HStack {
                            Text(run.provider ?? "V5 Multi-Agent")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                            Spacer()
                            Label("阅读摘要", systemImage: "chevron.right")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.accent)
                        }
                    }
                    .iosCard()
                }
                .buttonStyle(.plain)
            }
        }
    }

    // MARK: - Price & Drawdown Alerts

    @ViewBuilder
    private var alertsList: some View {
        if alerts.isEmpty && !isLoading {
            emptyState(
                icon: "bell.badge",
                title: "暂无告警规则",
                subtitle: "点击右上角「新建告警」配置价格突破、RSI 极值或账户回撤预警。"
            )
        } else {
            ForEach(alerts) { rule in
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            Text(rule.symbol)
                                .font(.system(size: 15, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            ObsidianPill(
                                text: conditionLabel(rule.conditionType),
                                color: rule.enabled ? IOSTheme.info : IOSTheme.textMuted
                            )
                        }
                        Text("阈值：\(String(format: "%.4g", rule.threshold)) · 已触发 \(rule.triggerCount) 次")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .monospacedDigit()
                        if let note = rule.note, !note.isEmpty {
                            Text(note)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    Spacer()
                    Toggle("", isOn: Binding(
                        get: { rule.enabled },
                        set: { newVal in Task { await toggleAlert(rule, enabled: newVal) } }
                    ))
                    .labelsHidden()
                    .tint(IOSTheme.accent)
                }
                .iosCard(padding: 14)
                .contextMenu {
                    Button(role: .destructive) {
                        Task { await deleteAlert(rule) }
                    } label: {
                        Label("删除告警", systemImage: "trash")
                    }
                }
            }
        }
    }

    private func emptyState(icon: String, title: String, subtitle: String) -> some View {
        VStack(spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 28))
                .foregroundStyle(IOSTheme.textMuted)
            Text(title)
                .font(IOSTheme.sectionTitle)
                .foregroundStyle(IOSTheme.text)
            Text(subtitle)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 24)
        .iosCard()
    }

    private func conditionLabel(_ raw: String) -> String {
        switch raw {
        case "price_above": return "价格上穿"
        case "price_below": return "价格下穿"
        case "change_pct_above": return "涨幅超限"
        case "change_pct_below": return "跌幅超限"
        case "rsi_below": return "RSI 超卖"
        case "rsi_above": return "RSI 超买"
        case "drawdown_above": return "回撤预警"
        default: return raw
        }
    }

    // MARK: - Actions

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let sigTask = try? api.getSignals(limit: 30)
        async let runTask = try? api.getResearchRuns(limit: 20)
        async let alertTask = try? api.getAlerts()

        if let s = await sigTask {
            signals = s
            env.unreadSignalsCount = s.filter {
                let st = $0.status.lowercased()
                return st == "pending" || st == "active" || st == "new"
            }.count
        }
        if let r = await runTask { researchRuns = r }
        if let a = await alertTask { alerts = a }
        isLoading = false
    }

    private func observePaper(_ sig: IOSMobileSignalItem) async {
        do {
            try await api.observePaperSignal(id: sig.id)
            toastMsg = "已为 \(sig.symbol) 开启 $1,000 模拟跟踪"
            errorMsg = nil
        } catch {
            errorMsg = error.localizedDescription
        }
    }

    private func dismissSignal(_ sig: IOSMobileSignalItem) async {
        do {
            try await api.archiveSignal(id: sig.id)
            signals.removeAll { $0.id == sig.id }
            toastMsg = "已归档 \(sig.symbol) 信号"
        } catch {
            errorMsg = error.localizedDescription
        }
    }

    private func toggleAlert(_ rule: IOSMobileAlertRule, enabled: Bool) async {
        do {
            let updated = try await api.toggleAlert(id: rule.id, enabled: enabled)
            if let idx = alerts.firstIndex(where: { $0.id == rule.id }) {
                alerts[idx] = updated
            }
        } catch {
            errorMsg = error.localizedDescription
        }
    }

    private func deleteAlert(_ rule: IOSMobileAlertRule) async {
        do {
            try await api.deleteAlert(id: rule.id)
            alerts.removeAll { $0.id == rule.id }
        } catch {
            errorMsg = error.localizedDescription
        }
    }
}

// MARK: - AI Executive Brief Reader Sheet

private struct IOSResearchReaderSheet: View {
    let run: IOSMobileResearchRun
    let onQuickOrder: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.background.ignoresSafeArea()
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        HStack {
                            Text(run.symbol)
                                .font(.system(size: 24, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.platinum)
                            Spacer()
                            ObsidianPill(
                                text: (run.rating ?? run.status).uppercased(),
                                color: IOSTheme.accent
                            )
                        }

                        if let model = run.model ?? run.provider {
                            Text("分析引擎：\(model)")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }

                        VStack(alignment: .leading, spacing: 8) {
                            IOSSectionLabel(text: "Executive Thesis")
                            Text(run.finalDecision ?? "该研报尚无最终结论文本，请稍后刷新或前往 Web 端查看完整过程。")
                                .font(.system(size: 15, weight: .regular))
                                .lineSpacing(5)
                                .foregroundStyle(IOSTheme.text)
                        }
                        .iosCard()

                        Button {
                            onQuickOrder()
                        } label: {
                            Label("按此标的快捷下单", systemImage: "bolt.fill")
                                .font(.system(size: 15, weight: .bold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 13)
                                .background(IOSTheme.accent)
                                .foregroundStyle(IOSTheme.onAccent)
                                .clipShape(RoundedRectangle(cornerRadius: 12))
                        }
                    }
                    .padding(18)
                }
            }
            .navigationTitle("AI 研报摘要")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                }
            }
        }
    }
}

// MARK: - Quick Create Alert Sheet

private struct IOSCreateAlertSheet: View {
    let client: LiveNetworkClient
    let onCreated: (IOSMobileAlertRule) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var symbol = "BTC/USDT"
    @State private var conditionType = "price_above"
    @State private var thresholdText = ""
    @State private var note = ""
    @State private var busy = false
    @State private var error: String?

    private let conditions: [(String, String)] = [
        ("price_above", "价格上穿"),
        ("price_below", "价格下穿"),
        ("rsi_below", "RSI 低于（超卖）"),
        ("rsi_above", "RSI 高于（超买）"),
        ("drawdown_above", "回撤超过 (%)"),
    ]

    var body: some View {
        NavigationStack {
            Form {
                Section("监控目标") {
                    TextField("标的（如 BTC/USDT 或 NVDA）", text: $symbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    Picker("触发条件", selection: $conditionType) {
                        ForEach(conditions, id: \.0) { item in
                            Text(item.1).tag(item.0)
                        }
                    }
                    TextField("阈值（如 100000）", text: $thresholdText)
                        .keyboardType(.decimalPad)
                    TextField("备注（可选）", text: $note)
                }

                if let error {
                    Section {
                        Text(error).foregroundStyle(IOSTheme.bear).font(IOSTheme.mono)
                    }
                }
            }
            .navigationTitle("新建价格告警")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") {
                        Task { await submit() }
                    }
                    .disabled(busy || symbol.isEmpty || Double(thresholdText) == nil)
                }
            }
        }
    }

    private func submit() async {
        guard let val = Double(thresholdText) else { return }
        busy = true
        error = nil
        do {
            let rule = try await IOSMobileAPI(client: client).createAlert(
                symbol: symbol,
                conditionType: conditionType,
                threshold: val,
                note: note
            )
            onCreated(rule)
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }
}

// MARK: - Launch V5 Multi-Agent Deep Research Sheet

private struct IOSLaunchAIResearchSheet: View {
    let client: LiveNetworkClient
    let onLaunched: (IOSMobileResearchRun) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var symbol = "BTC/USDT"
    @State private var market = "crypto"
    @State private var horizon = "medium"
    @State private var prompt = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("研判目标") {
                    TextField("标的（如 BTC/USDT、NVDA、0700.HK）", text: $symbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    Picker("市场", selection: $market) {
                        Text("Crypto").tag("crypto")
                        Text("美股").tag("us_stock")
                        Text("港股").tag("hk_stock")
                        Text("A股").tag("a_share")
                    }
                    .pickerStyle(.segmented)
                    Picker("周期视角", selection: $horizon) {
                        Text("短线").tag("short")
                        Text("中线").tag("medium")
                        Text("长线").tag("long")
                    }
                    .pickerStyle(.segmented)
                    TextField("补充问题或关注点（可选）", text: $prompt, axis: .vertical)
                        .lineLimit(2...4)
                }
                if let error {
                    Section { Text(error).foregroundStyle(IOSTheme.bear).font(IOSTheme.mono) }
                }
            }
            .navigationTitle("发起 V5 AI 深度研判")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("启动") { Task { await launch() } }
                        .disabled(busy || symbol.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
    }

    private func launch() async {
        busy = true
        error = nil
        do {
            let run = try await IOSMobileAPI(client: client).launchAIResearch(
                symbol: symbol,
                market: market,
                horizon: horizon,
                prompt: prompt
            )
            onLaunched(run)
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }
}

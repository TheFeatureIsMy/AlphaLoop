import SwiftUI

// MARK: - V3 Mobile Intelligence DTOs

private struct IOSResearchRunItem: Decodable, Identifiable {
    let id: Int
    let symbol: String
    let status: String
    let rating: String?
    let finalDecision: String?
    let provider: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, status, rating, provider
        case finalDecision = "final_decision"
    }
}

private struct IOSSignalListResponse: Decodable {
    let items: [IOSSignalItem]?
    let signals: [IOSSignalItem]?
}

private struct IOSSignalItem: Decodable, Identifiable {
    let id: String
    let symbol: String
    let direction: String
    let status: String
    let score: Double?
    let confidence: Double?
    let sourceType: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, direction, status, score, confidence
        case sourceType = "source_type"
    }
}

private struct IOSAlertsListResponse: Decodable {
    let alerts: [IOSAlertItem]
}

private struct IOSAlertItem: Decodable, Identifiable {
    let id: Int
    let symbol: String
    let conditionType: String
    let threshold: Double
    let enabled: Bool
    let triggerCount: Int

    enum CodingKeys: String, CodingKey {
        case id, symbol, threshold, enabled
        case conditionType = "condition_type"
        case triggerCount = "trigger_count"
    }
}

private struct IOSGenericOkResponse: Decodable {
    let status: String?
    let sent: Bool?
}

/// Mobile-first AI Research Report reader, Signal approval queue, and Real-Time Alerts monitor.
struct IOSResearchAndSignalsView: View {
    let client: LiveNetworkClient

    @State private var segment: Int = 0
    @State private var runs: [IOSResearchRunItem] = []
    @State private var signals: [IOSSignalItem] = []
    @State private var alerts: [IOSAlertItem] = []
    @State private var isLoading = false
    @State private var toastMsg: String?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        headerRow

                        Picker("模式", selection: $segment) {
                            Text("AI 研报").tag(0)
                            Text("信号审批").tag(1)
                            Text("实时告警").tag(2)
                        }
                        .pickerStyle(.segmented)

                        if let toastMsg {
                            Text(toastMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45))
                        }

                        if let error {
                            Text(error)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45))
                        }

                        if segment == 0 {
                            researchSection
                        } else if segment == 1 {
                            signalsSection
                        } else {
                            alertsSection
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 10)
                    .padding(.bottom, 100)
                }
                .refreshable { await loadAll() }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task { await loadAll() }
        }
    }

    private var headerRow: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 4) {
                IOSSectionLabel(text: "AI Alpha & Signals")
                Text("投研与信号")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            ObsidianPill(
                text: "\(runs.count) 研报 · \(signals.count) 信号",
                color: IOSTheme.accent
            )
        }
    }

    @ViewBuilder
    private var researchSection: some View {
        if runs.isEmpty && !isLoading {
            Text("暂无 AI 多智体研报，可在 Web 端或信号中发起深度研判。")
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.textSecondary)
                .iosCard()
        } else {
            ForEach(runs.prefix(20)) { run in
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
                    if let summary = run.finalDecision, !summary.isEmpty {
                        Text(summary)
                            .font(.system(size: 12.5))
                            .foregroundStyle(IOSTheme.textSecondary)
                            .lineLimit(4)
                    }
                }
                .iosCard()
            }
        }
    }

    @ViewBuilder
    private var signalsSection: some View {
        if signals.isEmpty && !isLoading {
            Text("暂无活跃交易信号。")
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.textSecondary)
                .iosCard()
        } else {
            ForEach(signals.prefix(20)) { sig in
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text(sig.symbol)
                            .font(.system(size: 15, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.text)
                        ObsidianPill(
                            text: sig.direction.uppercased(),
                            color: sig.direction.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                        )
                        Spacer()
                        if let sc = sig.score {
                            Text(String(format: "%.0f分", sc))
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.accent)
                        }
                    }
                    HStack(spacing: 8) {
                        Button {
                            Task { await observePaper(sig) }
                        } label: {
                            Text("+ 模拟跟踪")
                                .font(.system(size: 12, weight: .semibold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 8)
                                .background(IOSTheme.accent.opacity(0.18))
                                .foregroundStyle(IOSTheme.accent)
                                .clipShape(RoundedRectangle(cornerRadius: 8))
                        }
                        Button {
                            Task { await pushOrderTicket(sig) }
                        } label: {
                            Text("推送挂单")
                                .font(.system(size: 12, weight: .semibold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 8)
                                .background(IOSTheme.surface)
                                .foregroundStyle(IOSTheme.text)
                                .clipShape(RoundedRectangle(cornerRadius: 8))
                        }
                    }
                }
                .iosCard()
            }
        }
    }

    @ViewBuilder
    private var alertsSection: some View {
        if alerts.isEmpty && !isLoading {
            Text("暂无价格/指标/回撤告警规则。")
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.textSecondary)
                .iosCard()
        } else {
            ForEach(alerts) { al in
                HStack {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(al.symbol)
                            .font(.system(size: 15, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.text)
                        Text("\(al.conditionType) · \(String(format: "%.4g", al.threshold))")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    ObsidianPill(
                        text: al.enabled ? "监控中(\(al.triggerCount))" : "已暂停",
                        color: al.enabled ? IOSTheme.bull : IOSTheme.textMuted
                    )
                }
                .iosCard()
            }
        }
    }

    private func loadAll() async {
        isLoading = true
        error = nil
        do {
            if let r: [IOSResearchRunItem] = try? await client.get("/api/ai-research/runs?limit=20") {
                runs = r
            }
            if let s: IOSSignalListResponse = try? await client.get("/api/v2/signals?limit=25") {
                signals = s.items ?? s.signals ?? []
            }
            if let a: IOSAlertsListResponse = try? await client.get("/api/v2/alerts-v2") {
                alerts = a.alerts
            }
        }
        isLoading = false
    }

    private func observePaper(_ sig: IOSSignalItem) async {
        do {
            let _: IOSGenericOkResponse = try await client.post(
                "/api/v2/signals/\(sig.id)/observe-paper",
                body: ["size_usdt": 1000.0]
            )
            toastMsg = "已为 \(sig.symbol) 开启模拟跟踪"
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func pushOrderTicket(_ sig: IOSSignalItem) async {
        do {
            let _: IOSGenericOkResponse = try await client.post(
                "/api/v2/signals/\(sig.id)/push-order-ticket",
                body: [String: String]()
            )
            toastMsg = "已推送 \(sig.symbol) 挂单指令"
        } catch {
            self.error = error.localizedDescription
        }
    }
}

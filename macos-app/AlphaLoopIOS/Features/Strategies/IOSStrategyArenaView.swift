import SwiftUI

/// Refined Strategy Execution View (策略实况):
/// Native iOS 26 chrome, real strategy telemetry (driven by real open positions & deployments,
/// with an optional replay simulation toggle instead of fake hardcoded balances),
/// clean hairline execution process timeline & harvest vault.
struct IOSStrategyArenaView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var deployments: [IOSMobileDeployment] = []
    @State private var strategyRuns: [IOSStrategyRunItem] = []
    @State private var runLedger: [IOSStrategyRunLedgerEvent] = []
    @State private var paperPositions: [IOSPaperPositionItem] = []
    @State private var selectedDeploymentId: Int?
    @State private var isReplaying = false
    @State private var replaySeed: Date = Date()
    @State private var isLoading = false
    @State private var actionBusyId: Int?
    @State private var feedbackMsg: String?
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    private var modeDeployments: [IOSMobileDeployment] {
        let targetMode = env.accountMode == .paper ? "paper" : "live"
        let matched = deployments.filter { ($0.executionMode ?? "paper").lowercased() == targetMode }
        return matched.isEmpty ? deployments : matched
    }

    private var activeDeployment: IOSMobileDeployment? {
        if let sid = selectedDeploymentId, let found = modeDeployments.first(where: { $0.id == sid }) {
            return found
        }
        return modeDeployments.first
    }

    private var activeSymbol: String {
        activeDeployment?.symbols.first ?? paperPositions.first(where: { $0.status == "open" })?.symbol ?? "BTC/USDT"
    }

    private var matchingOpenPosition: IOSPaperPositionItem? {
        paperPositions.first {
            $0.status == "open" && $0.symbol.uppercased() == activeSymbol.uppercased()
        } ?? paperPositions.first(where: { $0.status == "open" })
    }

    private var closedTrades: [IOSPaperPositionItem] {
        paperPositions.filter { $0.status == "closed" }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        if !modeDeployments.isEmpty {
                            botSelectorStrip
                        }

                        liveTelemetryStageCard

                        if let feedbackMsg {
                            Text(feedbackMsg)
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

                        executionProcessSection
                        harvestVaultSection
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .padding(.bottom, 100)
                }
                .refreshable {
                    IOSHaptics.lightTap()
                    await loadAll()
                }
            }
            .navigationTitle("策略实况")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        IOSHaptics.selection()
                        isReplaying.toggle()
                        if isReplaying { replaySeed = Date() }
                    } label: {
                        Text(isReplaying ? "返回实时" : "过程演练")
                            .font(.system(size: 13, weight: .semibold))
                    }
                }
            }
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
        }
    }

    // MARK: - Running Bots Selector

    private var botSelectorStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(modeDeployments) { dep in
                    let selected = dep.id == activeDeployment?.id
                    let running = dep.status.lowercased() == "active" || dep.status.lowercased() == "running"
                    let pnl = dep.realizedPnl ?? 0
                    Button {
                        IOSHaptics.selection()
                        selectedDeploymentId = dep.id
                    } label: {
                        HStack(spacing: 8) {
                            Circle()
                                .fill(running ? IOSTheme.bull : IOSTheme.warning)
                                .frame(width: 6, height: 6)
                            Text(dep.name)
                                .font(.system(size: 13, weight: selected ? .semibold : .medium))
                                .foregroundStyle(selected ? IOSTheme.platinum : IOSTheme.textSecondary)
                                .lineLimit(1)
                            Text(IOSTheme.formatUSD(pnl, signed: true))
                                .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                                .foregroundStyle(env.gainColor(for: pnl))
                                .monospacedDigit()
                        }
                        .padding(.horizontal, 13)
                        .padding(.vertical, 8)
                        .background(selected ? Color.white.opacity(0.12) : IOSTheme.card, in: Capsule())
                        .overlay(Capsule().stroke(selected ? Color.white.opacity(0.24) : IOSTheme.border, lineWidth: 0.6))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    // MARK: - Real Data-Driven Telemetry Stage + Inline Strategy Controls

    private var liveTelemetryStageCard: some View {
        let dep = activeDeployment
        let pos = matchingOpenPosition
        let isRunning = dep.map { $0.status.lowercased() == "active" || $0.status.lowercased() == "running" } ?? false
        let realized = dep?.realizedPnl ?? closedTrades.reduce(0) { $0 + $1.pnlUsdt }
        let livePnl = pos?.pnlUsdt ?? realized

        return VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(dep?.name ?? "策略引擎待命")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(IOSTheme.platinum)
                    Text("\(activeSymbol) · \(dep?.timeframe ?? "1h") · \((dep?.brokerProvider ?? "paper").uppercased())")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                ObsidianPill(
                    text: isReplaying ? "演练模式" : (isRunning ? "运行中" : "已暂停"),
                    color: isReplaying ? IOSTheme.info : (isRunning ? IOSTheme.bull : IOSTheme.warning)
                )
            }

            if isReplaying {
                IOSStrategyReplayCanvas(
                    symbol: activeSymbol,
                    entryPrice: pos?.entryPrice ?? 95400,
                    takeProfit: pos?.takeProfit ?? ((pos?.entryPrice ?? 95400) * 1.045),
                    replaySeed: replaySeed,
                    accentColor: env.accountMode.accentColor
                )
                .frame(height: 200)
            } else if let pos {
                // Real live open position telemetry
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(IOSTheme.formatUSD(pos.pnlUsdt, signed: true))
                            .font(.system(size: 30, weight: .bold, design: .rounded))
                            .foregroundStyle(env.gainColor(for: pos.pnlUsdt))
                            .monospacedDigit()
                        Text(IOSTheme.formatPct(pos.pnlPct))
                            .font(.system(size: 14, weight: .semibold, design: .monospaced))
                            .foregroundStyle(env.gainColor(for: pos.pnlPct))
                            .monospacedDigit()
                        Spacer()
                        Button("看 K 线") {
                            env.inspectSymbol(pos.symbol, entryPrice: pos.entryPrice, stopLoss: pos.stopLoss, takeProfit: pos.takeProfit)
                        }
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(env.accountMode.accentColor)
                    }

                    Text("入场 \(IOSTheme.formatPrice(pos.entryPrice)) → 现价 \(IOSTheme.formatPrice(pos.currentPrice))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .monospacedDigit()

                    IOSSLTPProgressBar(
                        entry: pos.entryPrice,
                        current: pos.currentPrice,
                        stopLoss: pos.stopLoss,
                        takeProfit: pos.takeProfit,
                        side: pos.side
                    )
                }
                .padding(.vertical, 6)
            } else {
                // Calm live monitoring state (real heartbeat, zero fake P&L)
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text(IOSTheme.formatUSD(livePnl, signed: true))
                            .font(.system(size: 28, weight: .bold, design: .rounded))
                            .foregroundStyle(env.gainColor(for: livePnl))
                            .monospacedDigit()
                        Spacer()
                        IOSMiniECGWaveView(color: isRunning ? IOSTheme.bull : IOSTheme.accent, isRunning: isRunning)
                            .frame(width: 84, height: 26)
                    }
                    Text(dep?.lastSignal.map { "最近评估：\($0)" } ?? "策略处于实时监控扫描状态，等待满足 DSL 条件与风控校验后自动执行。")
                        .font(.system(size: 12.5))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .padding(.vertical, 4)
            }

            IOSHairlineDivider()

            // Inline 3-column metrics (no nested boxes)
            HStack {
                inlineMetric("累计落袋", IOSTheme.formatUSD(realized, signed: true), env.gainColor(for: realized))
                Spacer()
                inlineMetric("成交笔数", "\(dep?.totalOrders ?? closedTrades.count) 笔", IOSTheme.platinum)
                Spacer()
                inlineMetric("单笔风控", String(format: "%.1f%%", dep?.riskPerTradePct ?? 1.0), IOSTheme.accent)
            }

            if let dep {
                let busy = actionBusyId == dep.id
                HStack(spacing: 10) {
                    Button {
                        Task { await triggerControl(dep, action: "run-now") }
                    } label: {
                        HStack(spacing: 6) {
                            if busy { ProgressView().scaleEffect(0.75).tint(IOSTheme.onAccent) }
                            Text("立即扫描评估")
                                .font(.system(size: 13.5, weight: .semibold))
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 11)
                        .background(env.accountMode.accentColor, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                        .foregroundStyle(IOSTheme.onAccent)
                    }
                    .disabled(busy)

                    Button {
                        Task { await triggerControl(dep, action: isRunning ? "pause" : "resume") }
                    } label: {
                        Text(isRunning ? "暂停策略" : "恢复运行")
                            .font(.system(size: 13.5, weight: .semibold))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 11)
                            .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                            .foregroundStyle(isRunning ? IOSTheme.warning : IOSTheme.bull)
                    }
                    .disabled(busy)
                }
            }
        }
        .iosCard(padding: 16)
    }

    private func inlineMetric(_ label: String, _ val: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(IOSTheme.textMuted)
            Text(val)
                .font(.system(size: 14, weight: .semibold, design: .monospaced))
                .foregroundStyle(color)
                .monospacedDigit()
        }
    }

    // MARK: - Execution Process Timeline

    private var executionProcessSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("执行过程")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(runLedger.count) 条记录")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }

            VStack(spacing: 0) {
                if runLedger.isEmpty {
                    processRow(
                        color: IOSTheme.bull,
                        title: "行情与因子心跳正常",
                        detail: activeDeployment?.lastEvaluatedAt.map { "最近评估时间：\($0)" } ?? "等待下一根周期 K 线收盘评估"
                    )
                    IOSHairlineDivider()
                    processRow(
                        color: IOSTheme.info,
                        title: "风控防火墙与多周期守卫在线",
                        detail: "自动校验单笔风险、日回撤上限与杠杆强平安全垫"
                    )
                } else {
                    ForEach(Array(runLedger.prefix(8).enumerated()), id: \.element.id) { idx, ev in
                        processRow(
                            color: ev.eventType.lowercased().contains("fill") ? IOSTheme.bull : IOSTheme.accent,
                            title: ev.eventType.uppercased(),
                            detail: "\(ev.sourceSystem ?? "engine") · \(ev.eventTime ?? "")"
                        )
                        if idx < min(runLedger.count, 8) - 1 {
                            IOSHairlineDivider()
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
        }
    }

    private func processRow(color: Color, title: String, detail: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Circle()
                .fill(color)
                .frame(width: 7, height: 7)
                .padding(.top, 5)
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                Text(detail)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
        }
        .padding(.vertical, 12)
    }

    // MARK: - Harvest Vault (Closed Trades)

    private var harvestVaultSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("落袋战绩")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(closedTrades.count) 笔已平仓")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }

            VStack(spacing: 0) {
                if closedTrades.isEmpty {
                    Text("策略或跟单平仓结算后，每笔收益与过程归因将自动记录于此。")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, 16)
                } else {
                    ForEach(Array(closedTrades.prefix(8).enumerated()), id: \.element.id) { idx, trade in
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                Text("\(trade.symbol) · \(trade.side.lowercased() == "short" ? "做空" : "做多")")
                                    .font(.system(size: 14, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.platinum)
                                Text("入场 \(IOSTheme.formatPrice(trade.entryPrice)) → 结算 \(IOSTheme.formatPrice(trade.exitPrice ?? trade.currentPrice))")
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                                    .monospacedDigit()
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                Text(IOSTheme.formatUSD(trade.pnlUsdt, signed: true))
                                    .font(IOSTheme.monoMetric)
                                    .foregroundStyle(env.gainColor(for: trade.pnlUsdt))
                                    .monospacedDigit()
                                Text(IOSTheme.formatPct(trade.pnlPct))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(env.gainColor(for: trade.pnlPct))
                                    .monospacedDigit()
                            }
                        }
                        .padding(.vertical, 12)

                        if idx < min(closedTrades.count, 8) - 1 {
                            IOSHairlineDivider()
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
        }
    }

    // MARK: - Data & Controls

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let depTask = try? api.getDeployments()
        async let runTask = try? api.getStrategyRuns(limit: 10)
        async let posTask = try? api.getPaperPositions(refresh: true)

        if let deps = await depTask { deployments = deps }
        if let runs = await runTask {
            strategyRuns = runs
            if let firstRun = runs.first {
                if let events = try? await api.getStrategyRunLedger(runId: firstRun.id, limit: 15) {
                    runLedger = events
                }
            }
        }
        if let pos = await posTask { paperPositions = pos }
        isLoading = false
    }

    private func triggerControl(_ dep: IOSMobileDeployment, action: String) async {
        actionBusyId = dep.id
        errorMsg = nil
        feedbackMsg = nil
        IOSHaptics.mediumTap()
        do {
            try await api.controlDeployment(id: dep.id, action: action)
            feedbackMsg = action == "run-now"
                ? "已触发 \(dep.name) 立即扫描评估"
                : (action == "pause" ? "已暂停 \(dep.name)" : "已恢复运行 \(dep.name)")
            IOSHaptics.orderSuccess()
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        actionBusyId = nil
    }
}

// MARK: - Optional Interactive Strategy Execution Replay Canvas (Only Shown When User Taps "过程演练")

private struct IOSStrategyReplayCanvas: View {
    let symbol: String
    let entryPrice: Double
    let takeProfit: Double
    let replaySeed: Date
    let accentColor: Color

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let elapsed = max(0, timeline.date.timeIntervalSince(replaySeed))
            let cycle = elapsed.truncatingRemainder(dividingBy: 8.5)
            let phaseIdx = cycle < 1.8 ? 0 : (cycle < 3.0 ? 1 : (cycle < 6.8 ? 2 : 3))
            let progress = phaseIdx == 0 ? 0.0 : (phaseIdx == 1 ? (cycle - 1.8) / 1.2 * 0.16 : (phaseIdx == 2 ? 0.16 + ((cycle - 3.0) / 3.8) * 0.84 : 1.0))
            let labels = ["雷达扫描结构", "准星锁价入场", "盈利爬升 · 止损盾上移", "触及止盈 · 落袋结算"]

            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(Color(hex: "07090D"))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))

                Canvas { context, size in
                    let w = size.width
                    let h = size.height
                    let topPad: CGFloat = 38
                    let botPad: CGFloat = 30
                    let usable = max(30, h - topPad - botPad)
                    func yOf(_ n: Double) -> CGFloat { h - botPad - CGFloat(n) * usable }

                    let entryY = yOf(0.28)
                    let tpY = yOf(0.88)

                    var tpLine = Path()
                    tpLine.move(to: CGPoint(x: 10, y: tpY))
                    tpLine.addLine(to: CGPoint(x: w - 10, y: tpY))
                    context.stroke(tpLine, with: .color(IOSTheme.bull.opacity(0.45)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))

                    let samples = 60
                    var pts: [CGPoint] = []
                    for i in 0..<samples {
                        let f = Double(i) / Double(samples - 1)
                        let lt = f * cycle
                        let n: Double
                        if lt < 1.8 { n = 0.26 + sin(lt * 4.5) * 0.025 }
                        else if lt < 3.0 { n = 0.28 + ((lt - 1.8) / 1.2) * 0.10 }
                        else if lt < 6.8 {
                            let p = (lt - 3.0) / 3.8
                            n = 0.38 + p * 0.50 + sin(p * .pi * 4) * 0.03
                        } else { n = 0.90 }
                        pts.append(CGPoint(x: 12 + CGFloat(f) * (w - 32), y: yOf(n)))
                    }
                    guard let first = pts.first, let head = pts.last else { return }

                    if phaseIdx >= 2 {
                        var area = Path()
                        area.move(to: CGPoint(x: first.x, y: entryY))
                        for p in pts { area.addLine(to: p) }
                        area.addLine(to: CGPoint(x: head.x, y: entryY))
                        area.closeSubpath()
                        context.fill(
                            area,
                            with: .linearGradient(
                                Gradient(colors: [IOSTheme.bull.opacity(0.28), .clear]),
                                startPoint: CGPoint(x: 0, y: tpY),
                                endPoint: CGPoint(x: 0, y: entryY)
                            )
                        )
                    }

                    var line = Path()
                    line.move(to: first)
                    for p in pts.dropFirst() { line.addLine(to: p) }
                    context.stroke(line, with: .color(phaseIdx == 0 ? accentColor : IOSTheme.bull), style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))

                    let dot = Path(ellipseIn: CGRect(x: head.x - 3.5, y: head.y - 3.5, width: 7, height: 7))
                    context.fill(dot, with: .color(IOSTheme.platinum))
                }

                VStack {
                    HStack {
                        Text(labels[phaseIdx])
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(phaseIdx >= 2 ? IOSTheme.bull : accentColor)
                        Spacer()
                        Text(String(format: "+%.2fR 演示", progress * 2.2))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .monospacedDigit()
                    }
                    .padding(.horizontal, 12)
                    .padding(.top, 10)
                    Spacer()
                }
            }
        }
    }
}

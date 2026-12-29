import SwiftUI

/// Live 60fps Strategy Telemetry Arena (策略实况剧场):
/// Real-time sonar scan -> reticle lock-on -> emerald profit aurora +
/// ratcheting trailing-stop shield -> TP geometric harvest burst +
/// Live Strategy Deployment Controls + Execution Ledger + Harvest Vault.
struct IOSStrategyArenaView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var deployments: [IOSMobileDeployment] = []
    @State private var strategyRuns: [IOSStrategyRunItem] = []
    @State private var runLedger: [IOSStrategyRunLedgerEvent] = []
    @State private var paperPositions: [IOSPaperPositionItem] = []
    @State private var selectedDeploymentId: Int?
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
                    VStack(alignment: .leading, spacing: 13) {
                        headerRow
                        botSelectorStrip
                        liveTelemetryArenaCard

                        if let feedbackMsg {
                            Text(feedbackMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 11)
                        }
                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 11)
                        }

                        if let dep = activeDeployment {
                            deploymentControlsCard(dep)
                        }

                        executionProcessCard
                        harvestVaultCard
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 96)
                }
                .refreshable {
                    IOSHaptics.lightTap()
                    await loadAll()
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
        }
    }

    // MARK: - Header

    private var headerRow: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                IOSSectionLabel(text: "LIVE QUANT TELEMETRY ARENA")
                Text("策略实况")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            Button {
                IOSHaptics.mediumTap()
                replaySeed = Date()
            } label: {
                HStack(spacing: 5) {
                    ALVectorIcon(kind: .playArrow, size: 11, lineWidth: 1.8, color: env.accountMode.accentColor)
                    Text("重播猎杀过程")
                        .font(.system(size: 11, weight: .bold))
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .foregroundStyle(env.accountMode.accentColor)
                .liquidGlassCapsule(tint: env.accountMode.accentColor, interactive: true)
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: - Running Bots Selector Strip

    private var botSelectorStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                if modeDeployments.isEmpty {
                    botSelectorChip(
                        title: "量化策略引擎待命",
                        subtitle: "点右上角可演练猎杀动画",
                        pnlText: "READY",
                        isRunning: true,
                        selected: true
                    ) {}
                } else {
                    ForEach(modeDeployments) { dep in
                        let isSelected = dep.id == activeDeployment?.id
                        let running = dep.status.lowercased() == "active" || dep.status.lowercased() == "running"
                        let pnl = dep.realizedPnl ?? 0
                        botSelectorChip(
                            title: dep.name,
                            subtitle: "\(dep.symbols.first ?? "MULTI") · \(dep.timeframe)",
                            pnlText: IOSTheme.formatUSD(pnl, signed: true),
                            isRunning: running,
                            selected: isSelected
                        ) {
                            IOSHaptics.selection()
                            selectedDeploymentId = dep.id
                            replaySeed = Date()
                        }
                    }
                }
            }
        }
    }

    private func botSelectorChip(
        title: String,
        subtitle: String,
        pnlText: String,
        isRunning: Bool,
        selected: Bool,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 5) {
                    Circle()
                        .fill(isRunning ? IOSTheme.bull : IOSTheme.warning)
                        .frame(width: 6, height: 6)
                    Text(title)
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                        .lineLimit(1)
                }
                Text(subtitle)
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                Text(pnlText)
                    .font(.system(size: 12, weight: .heavy, design: .monospaced))
                    .foregroundStyle(selected ? env.accountMode.accentColor : IOSTheme.bull)
                    .monospacedDigit()
            }
            .frame(width: 146, alignment: .leading)
            .padding(11)
            .background(selected ? env.accountMode.accentColor.opacity(0.15) : IOSTheme.surface)
            .overlay(
                RoundedRectangle(cornerRadius: 14)
                    .stroke(selected ? env.accountMode.accentColor.opacity(0.55) : IOSTheme.border, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 14))
        }
        .buttonStyle(.plain)
    }

    // MARK: - 60FPS Live Telemetry Arena Card

    private var liveTelemetryArenaCard: some View {
        let pos = matchingOpenPosition
        let title = activeDeployment?.name ?? "AlphaLoop 动量引擎"
        let baseEntry = pos?.entryPrice ?? 95400.0
        let baseSL = pos?.stopLoss ?? (baseEntry * 0.97)
        let baseTP = pos?.takeProfit ?? (baseEntry * 1.055)
        let realized = activeDeployment?.realizedPnl ?? closedTrades.reduce(0) { $0 + $1.pnlUsdt }

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                HStack(spacing: 6) {
                    ALVectorIcon(kind: .reticle, size: 15, color: env.accountMode.accentColor)
                    Text("\(title) · \(activeSymbol)")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                        .lineLimit(1)
                }
                Spacer()
                Button("看 K 线") {
                    env.inspectSymbol(activeSymbol, entryPrice: baseEntry, stopLoss: baseSL, takeProfit: baseTP)
                }
                .font(IOSTheme.monoLabel)
                .foregroundStyle(env.accountMode.accentColor)
            }

            IOSStrategyTelemetryCanvas(
                symbol: activeSymbol,
                entryPrice: baseEntry,
                stopLoss: baseSL,
                takeProfit: baseTP,
                liveUnrealized: pos?.pnlUsdt,
                replaySeed: replaySeed,
                accentColor: env.accountMode.accentColor
            )
            .frame(height: 224)

            HStack(spacing: 8) {
                arenaStatBox("总成交", "\(activeDeployment?.totalOrders ?? closedTrades.count) 笔", IOSTheme.text)
                arenaStatBox("风险 / 笔", String(format: "%.1f%%", activeDeployment?.riskPerTradePct ?? 1.0), IOSTheme.accent)
                arenaStatBox("累计落袋", IOSTheme.formatUSD(realized, signed: true), env.gainColor(for: realized))
            }
        }
        .iosCard(accentBorder: env.accountMode.accentColor.opacity(0.42), padding: 13)
    }

    private func arenaStatBox(_ label: String, _ val: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
            Text(val)
                .font(.system(size: 12.5, weight: .heavy, design: .monospaced))
                .foregroundStyle(color)
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 8)
        .padding(.horizontal, 10)
        .background(IOSTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }

    // MARK: - Live Strategy Controls

    private func deploymentControlsCard(_ dep: IOSMobileDeployment) -> some View {
        let isRunning = dep.status.lowercased() == "active" || dep.status.lowercased() == "running"
        let busy = actionBusyId == dep.id

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Strategy Engine Controls")
                Spacer()
                ObsidianPill(
                    text: isRunning ? "RUNNING" : dep.status.uppercased(),
                    color: isRunning ? IOSTheme.bull : IOSTheme.warning
                )
            }

            if let sig = dep.lastSignal, !sig.isEmpty {
                HStack(spacing: 6) {
                    ALVectorIcon(kind: .radarSweep, size: 13, color: IOSTheme.info)
                    Text("最近评估信号：\(sig)")
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.text)
                }
            }
            if let err = dep.lastError, !err.isEmpty {
                Text("最近告警：\(err)")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.bear)
            }

            HStack(spacing: 10) {
                Button {
                    Task { await triggerControl(dep, action: "run-now") }
                } label: {
                    HStack(spacing: 5) {
                        if busy { ProgressView().scaleEffect(0.75).tint(IOSTheme.onAccent) }
                        Text("立即扫描评估")
                            .font(.system(size: 13, weight: .bold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                    .background(env.accountMode.accentColor)
                    .foregroundStyle(IOSTheme.onAccent)
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                }
                .disabled(busy)

                Button {
                    Task { await triggerControl(dep, action: isRunning ? "pause" : "resume") }
                } label: {
                    Text(isRunning ? "暂停策略" : "恢复运行")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(IOSTheme.surfaceElevated)
                        .foregroundStyle(isRunning ? IOSTheme.warning : IOSTheme.bull)
                        .overlay(
                            RoundedRectangle(cornerRadius: 10)
                                .stroke((isRunning ? IOSTheme.warning : IOSTheme.bull).opacity(0.45), lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                }
                .disabled(busy)
            }
        }
        .iosCard(padding: 13)
    }

    // MARK: - Real Execution Process Timeline (Ledger + Heartbeat)

    private var executionProcessCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Execution Process Log · 真实轨迹")
                Spacer()
                Text("\(runLedger.count) 事件")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }

            if runLedger.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    processStepRow(
                        color: IOSTheme.bull,
                        title: "实时行情与因子心跳正常",
                        detail: activeDeployment?.lastEvaluatedAt.map { "最近评估：\($0)" } ?? "等待下一根 K 线收盘触发 DSL 规则评估"
                    )
                    processStepRow(
                        color: IOSTheme.info,
                        title: "多周期守卫 & 风控防火墙在线",
                        detail: "自动校验单笔风险、日内回撤与杠杆安全垫，通过后自动路由执行"
                    )
                }
            } else {
                ForEach(runLedger.prefix(8)) { ev in
                    processStepRow(
                        color: ev.eventType.lowercased().contains("fill") ? IOSTheme.bull : IOSTheme.accent,
                        title: ev.eventType.uppercased(),
                        detail: "\(ev.sourceSystem ?? "engine") · \(ev.eventTime ?? "")"
                    )
                }
            }
        }
        .iosCard(padding: 13)
    }

    private func processStepRow(color: Color, title: String, detail: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Circle()
                .fill(color)
                .frame(width: 7, height: 7)
                .padding(.top, 5)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 12.5, weight: .bold, design: .monospaced))
                    .foregroundStyle(IOSTheme.text)
                Text(detail)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
        }
        .padding(.vertical, 3)
    }

    // MARK: - Harvest Vault (Closed Profit Stories)

    private var harvestVaultCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Harvest Vault · 落袋战绩金库")
                Spacer()
                Text("\(closedTrades.count) 笔已结")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }

            if closedTrades.isEmpty {
                Text("暂无已平仓落袋记录；策略或跟单止盈平仓后将自动收录至战绩金库。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            } else {
                ForEach(closedTrades.prefix(8)) { trade in
                    HStack {
                        HStack(spacing: 8) {
                            ALVectorIcon(
                                kind: .harvestTrend,
                                size: 15,
                                color: env.gainColor(for: trade.pnlUsdt)
                            )
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(trade.symbol) · \(trade.side.uppercased())")
                                    .font(.system(size: 13, weight: .bold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.text)
                                Text("入场 \(IOSTheme.formatPrice(trade.entryPrice)) → 结算 \(IOSTheme.formatPrice(trade.exitPrice ?? trade.currentPrice))")
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                                    .monospacedDigit()
                            }
                        }
                        Spacer()
                        ObsidianPill(
                            text: "\(IOSTheme.formatUSD(trade.pnlUsdt, signed: true)) (\(IOSTheme.formatPct(trade.pnlPct)))",
                            color: env.gainColor(for: trade.pnlUsdt)
                        )
                    }
                    .padding(10)
                    .background(IOSTheme.surface)
                    .clipShape(RoundedRectangle(cornerRadius: 11))
                }
            }
        }
        .iosCard(padding: 13)
    }

    // MARK: - Data Loading & Control Actions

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
                ? "已触发 \(dep.name) 立即评估扫描"
                : (action == "pause" ? "已暂停策略 \(dep.name)" : "已恢复运行 \(dep.name)")
            IOSHaptics.orderSuccess()
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        actionBusyId = nil
    }
}

// MARK: - Native 60FPS SwiftUI Canvas Telemetry Arena

private struct IOSStrategyTelemetryCanvas: View {
    let symbol: String
    let entryPrice: Double
    let stopLoss: Double
    let takeProfit: Double
    let liveUnrealized: Double?
    let replaySeed: Date
    let accentColor: Color

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let elapsed = max(0, timeline.date.timeIntervalSince(replaySeed))
            let cycle = elapsed.truncatingRemainder(dividingBy: 9.0) // 9-second smooth telemetry loop
            let phase: ArenaPhase = cycle < 1.8 ? .scan : (cycle < 3.0 ? .lock : (cycle < 7.2 ? .climb : .harvest))
            let progress: Double = {
                switch phase {
                case .scan: return 0.0
                case .lock: return (cycle - 1.8) / 1.2 * 0.14
                case .climb: return 0.14 + ((cycle - 3.0) / 4.2) * 0.86
                case .harvest: return 1.0
                }
            }()
            let span = max(takeProfit - entryPrice, entryPrice * 0.02)
            let displayPrice = entryPrice + progress * span
            let displayPnl = liveUnrealized ?? (progress * 1140.0)
            let displayR = progress * 2.4

            ZStack {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(
                        RadialGradient(
                            colors: [
                                (phase == .scan ? accentColor : IOSTheme.bull).opacity(0.14),
                                Color(hex: "05080D"),
                            ],
                            center: .top,
                            startRadius: 8,
                            endRadius: 210
                        )
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .stroke(Color.white.opacity(0.14), lineWidth: 1)
                    )

                Canvas { context, size in
                    drawTelemetry(
                        context: &context,
                        size: size,
                        cycle: cycle,
                        phase: phase,
                        progress: progress
                    )
                }

                // Top Live Odometer HUD
                VStack {
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(IOSTheme.formatUSD(displayPnl, signed: true))
                                .font(.system(size: 24, weight: .black, design: .monospaced))
                                .foregroundStyle(displayPnl >= 0 ? IOSTheme.bull : IOSTheme.bear)
                                .monospacedDigit()
                                .contentTransition(.numericText())
                            Text(String(format: "R-MULTIPLE · %+.2fR", displayR))
                                .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            Text(IOSTheme.formatPrice(displayPrice))
                                .font(.system(size: 13, weight: .heavy, design: .monospaced))
                                .foregroundStyle(IOSTheme.platinum)
                                .monospacedDigit()
                            Text(phase.badgeText)
                                .font(.system(size: 9.5, weight: .heavy, design: .monospaced))
                                .padding(.horizontal, 7)
                                .padding(.vertical, 2.5)
                                .background(phase.badgeColor.opacity(0.2))
                                .foregroundStyle(phase.badgeColor)
                                .clipShape(Capsule())
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.top, 10)

                    Spacer()

                    // Bottom Live Telemetry Status Ticker
                    HStack(spacing: 7) {
                        Circle()
                            .fill(phase.badgeColor)
                            .frame(width: 6, height: 6)
                        Text(phase.narration(symbol: symbol))
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                            .lineLimit(1)
                        Spacer()
                        Text("LIVE")
                            .font(.system(size: 9.5, weight: .heavy, design: .monospaced))
                            .foregroundStyle(accentColor)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(Color(hex: "06090F").opacity(0.76))
                    .overlay(
                        RoundedRectangle(cornerRadius: 9)
                            .stroke(Color.white.opacity(0.1), lineWidth: 0.8)
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 9))
                    .padding(.horizontal, 10)
                    .padding(.bottom, 9)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
    }

    private enum ArenaPhase {
        case scan, lock, climb, harvest

        var badgeText: String {
            switch self {
            case .scan: return "SONAR SCAN"
            case .lock: return "TARGET LOCKED"
            case .climb: return "PROFIT CLIMB"
            case .harvest: return "TP HARVESTED"
            }
        }

        var badgeColor: Color {
            switch self {
            case .scan: return IOSTheme.accent
            case .lock: return IOSTheme.info
            case .climb: return IOSTheme.bull
            case .harvest: return IOSTheme.bull
            }
        }

        func narration(symbol: String) -> String {
            switch self {
            case .scan: return "雷达声呐扫描 \(symbol) 量价结构与盘口失衡…"
            case .lock: return "因子共振命中 · 风控安检绿灯 → 准星锁价入场"
            case .climb: return "盈利极光扩张 · 移动止损盾同步抬升锁定利润"
            case .harvest: return "触及止盈激光线 · 盈利落袋写入战绩金库"
            }
        }
    }

    private func drawTelemetry(
        context: inout GraphicsContext,
        size: CGSize,
        cycle: Double,
        phase: ArenaPhase,
        progress: Double
    ) {
        let w = size.width
        let h = size.height
        let topPad: CGFloat = 54
        let botPad: CGFloat = 44
        let usableH = max(40, h - topPad - botPad)

        func yOf(_ norm: Double) -> CGFloat {
            h - botPad - CGFloat(norm) * usableH
        }

        // 1. Subtle vector telemetry grid
        var grid = Path()
        for x in stride(from: CGFloat(28), to: w, by: 42) {
            grid.move(to: CGPoint(x: x, y: 0))
            grid.addLine(to: CGPoint(x: x, y: h))
        }
        for y in stride(from: CGFloat(32), to: h, by: 32) {
            grid.move(to: CGPoint(x: 0, y: y))
            grid.addLine(to: CGPoint(x: w, y: y))
        }
        context.stroke(grid, with: .color(Color.white.opacity(0.045)), lineWidth: 0.8)

        let entryNorm = 0.28
        let tpNorm = 0.90
        let tpY = yOf(tpNorm)
        let entryY = yOf(entryNorm)

        // 2. TP Laser Line
        var tpLine = Path()
        tpLine.move(to: CGPoint(x: 10, y: tpY))
        tpLine.addLine(to: CGPoint(x: w - 10, y: tpY))
        context.stroke(tpLine, with: .color(IOSTheme.bull.opacity(0.55)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))

        // 3. Entry & Trailing Stop Shield Lines
        if phase != .scan {
            var entryLine = Path()
            entryLine.move(to: CGPoint(x: 10, y: entryY))
            entryLine.addLine(to: CGPoint(x: w - 10, y: entryY))
            context.stroke(entryLine, with: .color(accentColor.opacity(0.55)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))

            let shieldNorm = max(0.14, entryNorm + progress * (tpNorm - entryNorm) - 0.22)
            let shY = yOf(shieldNorm)
            var shLine = Path()
            shLine.move(to: CGPoint(x: 10, y: shY))
            shLine.addLine(to: CGPoint(x: w - 10, y: shY))
            context.stroke(shLine, with: .color(IOSTheme.info.opacity(0.75)), style: StrokeStyle(lineWidth: 1.1, dash: [3, 3]))
        }

        // 4. Live Price Ribbon Points
        let sampleCount = 68
        let spanX = w - 42
        var pts: [CGPoint] = []
        pts.reserveCapacity(sampleCount)
        for i in 0..<sampleCount {
            let frac = Double(i) / Double(sampleCount - 1)
            let localT = frac * cycle
            let n: Double
            if localT < 1.8 {
                n = 0.26 + sin(localT * 4.5) * 0.03
            } else if localT < 3.0 {
                let p = (localT - 1.8) / 1.2
                n = 0.28 + p * 0.10 + sin(localT * 8.0) * 0.015
            } else if localT < 7.2 {
                let p = (localT - 3.0) / 4.2
                n = 0.38 + p * 0.54 + sin(p * .pi * 5.0) * 0.035
            } else {
                n = 0.93 + sin((localT - 7.2) * 5.0) * 0.015
            }
            pts.append(CGPoint(x: 14 + CGFloat(frac) * spanX, y: yOf(n)))
        }

        guard let first = pts.first, let head = pts.last else { return }

        // 5. Electric Profit Aurora Fill
        if phase == .climb || phase == .harvest {
            var area = Path()
            area.move(to: CGPoint(x: first.x, y: entryY))
            for pt in pts { area.addLine(to: pt) }
            area.addLine(to: CGPoint(x: head.x, y: entryY))
            area.closeSubpath()
            context.fill(
                area,
                with: .linearGradient(
                    Gradient(colors: [IOSTheme.bull.opacity(0.36), IOSTheme.bull.opacity(0.02)]),
                    startPoint: CGPoint(x: 0, y: tpY),
                    endPoint: CGPoint(x: 0, y: entryY)
                )
            )
        }

        // 6. Glowing Price Stroke
        var ribbon = Path()
        ribbon.move(to: first)
        for pt in pts.dropFirst() { ribbon.addLine(to: pt) }
        let strokeCol = phase == .scan ? accentColor : IOSTheme.bull
        context.stroke(ribbon, with: .color(strokeCol.opacity(0.35)), style: StrokeStyle(lineWidth: 6, lineCap: .round, lineJoin: .round))
        context.stroke(ribbon, with: .color(strokeCol), style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))

        // 7. Phase-Specific Motion FX
        if phase == .scan {
            let r = CGFloat((cycle * 26).truncatingRemainder(dividingBy: 34))
            let alpha = max(0, 1.0 - Double(r / 34.0))
            let ring = Path(ellipseIn: CGRect(x: head.x - r, y: head.y - r, width: r * 2, height: r * 2))
            context.stroke(ring, with: .color(accentColor.opacity(alpha)), lineWidth: 1.4)
        } else if phase == .lock {
            let s: CGFloat = 13
            let reticle = Path(ellipseIn: CGRect(x: head.x - s, y: head.y - s, width: s * 2, height: s * 2))
            context.stroke(reticle, with: .color(accentColor), lineWidth: 1.6)
            var cross = Path()
            cross.move(to: CGPoint(x: head.x - s - 5, y: head.y)); cross.addLine(to: CGPoint(x: head.x - s + 4, y: head.y))
            cross.move(to: CGPoint(x: head.x + s - 4, y: head.y)); cross.addLine(to: CGPoint(x: head.x + s + 5, y: head.y))
            context.stroke(cross, with: .color(accentColor), lineWidth: 1.5)
        } else if phase == .harvest {
            let burstT = min(1.0, (cycle - 7.2) / 1.4)
            let alpha = max(0, 1.0 - burstT)
            for k in 0..<20 {
                let ang = (Double(k) / 20.0) * .pi * 2.0
                let dist = CGFloat(burstT * (26.0 + Double(k % 4) * 10.0))
                let px = head.x + CGFloat(cos(ang)) * dist
                let py = head.y + CGFloat(sin(ang)) * dist
                let shard = Path(CGRect(x: px - 1.8, y: py - 1.8, width: 3.6, height: 3.6))
                context.fill(shard, with: .color((k % 2 == 0 ? IOSTheme.bull : accentColor).opacity(alpha)))
            }
        }

        // Laser head dot
        let dot = Path(ellipseIn: CGRect(x: head.x - 3.8, y: head.y - 3.8, width: 7.6, height: 7.6))
        context.fill(dot, with: .color(IOSTheme.platinum))
    }
}

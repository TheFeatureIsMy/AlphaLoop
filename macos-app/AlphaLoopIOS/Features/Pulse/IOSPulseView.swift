import SwiftUI

struct IOSPulseView: View {
    @Bindable var env: IOSAppEnvironment
    @Environment(\.scenePhase) private var scenePhase

    @State private var paperAccount: IOSPaperAccountSummary?
    @State private var paperPositions: [IOSPaperPositionItem] = []
    @State private var overviewBFF: DashboardBFFResponse?
    @State private var livePositions: [PositionBFFResponse] = []
    @State private var deployments: [IOSMobileDeployment] = []
    @State private var equityPoints: [IOSJournalEquityPoint] = []
    @State private var marketTape: [IOSMarketTapeItem] = []
    @State private var riskOverview: RiskOverviewBFFResponse?
    @State private var cachedSnapshot: IOSPulseCacheSnapshot?
    @State private var shareImageURL: URL?

    @State private var isLoading = false
    @State private var lastSynced: Date?
    @State private var errorMessage: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        topBar
                        modeHeaderRow

                        if let alertBanner = riskOrDegradedBanner {
                            alertBanner
                        }

                        heroEquityCard
                        if !marketTape.isEmpty {
                            liveTapeStrip
                        }
                        positionsPreviewCard
                        runningBotsStrip
                        signalsCalloutCard

                        if let liveMsg = env.liveActivityManager.statusMessage {
                            Text(liveMsg)
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .iosCard(padding: 10)
                        }

                        if let errorMessage {
                            Text(errorMessage)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.4), padding: 12)
                        }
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
                cachedSnapshot = env.loadPulseSnapshot()
                await loadAll()
            }
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)-\(scenePhase)") {
                guard scenePhase == .active else { return }
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(15))
                    guard !Task.isCancelled else { break }
                    await loadAll()
                }
            }
            .onChange(of: env.realtimeSocket.eventCounter) { _, _ in
                Task { await loadAll() }
            }
        }
    }

    // MARK: - Top Bar & Mode Context

    private var topBar: some View {
        HStack(spacing: 10) {
            Button {
                IOSHaptics.lightTap()
                env.showProfileSheet = true
            } label: {
                Image(systemName: "person.crop.circle.fill")
                    .font(.system(size: 26))
                    .foregroundStyle(IOSTheme.textSecondary)
                    .frame(width: 36, height: 36)
            }
            .accessibilityLabel("设置")

            VStack(alignment: .leading, spacing: 1) {
                Text("ALPHALOOP")
                    .font(.system(size: 13, weight: .heavy, design: .rounded))
                    .tracking(0.8)
                    .foregroundStyle(IOSTheme.text)
                HStack(spacing: 5) {
                    Circle()
                        .fill(wsStatusColor)
                        .frame(width: 6, height: 6)
                    Text(syncLabel)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }

            Spacer()

            IOSAccountModeStrip(mode: $env.accountMode)
        }
    }

    private var wsStatusColor: Color {
        if env.realtimeSocket.state == .connected { return IOSTheme.bull }
        if errorMessage != nil { return IOSTheme.bear }
        return IOSTheme.warning
    }

    private var modeHeaderRow: some View {
        HStack(alignment: .center, spacing: 8) {
            Text("态势")
                .font(IOSTheme.title)
                .foregroundStyle(IOSTheme.text)
            Spacer()
            IOSGlassGroup(spacing: 8) {
                HStack(spacing: 8) {
                    Button {
                        Task { await toggleDynamicIsland() }
                    } label: {
                        Label(
                            env.liveActivityManager.isActive ? "灵动岛运行中" : "开启灵动岛",
                            systemImage: env.liveActivityManager.isActive ? "record.circle.fill" : "capsule.inset.filled"
                        )
                        .font(.system(size: 11.5, weight: .bold))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .foregroundStyle(env.liveActivityManager.isActive ? IOSTheme.bull : IOSTheme.accent)
                        .liquidGlassCapsule(
                            tint: env.liveActivityManager.isActive ? IOSTheme.bull : IOSTheme.accent,
                            interactive: true
                        )
                    }
                    .buttonStyle(.plain)

                    if let shareImageURL {
                        ShareLink(item: shareImageURL) {
                            Image(systemName: "square.and.arrow.up")
                                .font(.system(size: 13, weight: .semibold))
                                .frame(width: 30, height: 30)
                                .foregroundStyle(IOSTheme.text)
                                .liquidGlassCapsule(interactive: true)
                        }
                    }
                }
            }
        }
    }

    private var syncLabel: String {
        if env.realtimeSocket.state == .connected { return "WSS 实时通道" }
        if isLoading { return "同步中…" }
        if let lastSynced {
            let secs = Int(Date().timeIntervalSince(lastSynced))
            if secs < 15 { return "已同步" }
            if secs < 60 { return "\(secs)秒前" }
            return "\(secs / 60)分钟前"
        }
        if let cachedSnapshot {
            let mins = max(1, Int(Date().timeIntervalSince(cachedSnapshot.savedAt) / 60))
            return "离线缓存 · \(mins)分前"
        }
        return "等待连接"
    }

    // MARK: - Conditional Risk / Degraded Banner

    private var riskOrDegradedBanner: AnyView? {
        let locked = riskOverview?.emergencyLocked == true
            || (riskOverview?.activeLocks.contains { $0["lock"] == "manual_block" } ?? false)
        let riskState = (riskOverview?.state ?? overviewBFF?.risk.globalState ?? "normal").lowercased()
        let abnormal = locked || (riskState != "normal" && riskState != "healthy" && riskState != "unknown")
        guard abnormal else { return nil }

        return AnyView(
            Button {
                IOSHaptics.warning()
                env.selectedTab = .shield
            } label: {
                HStack(spacing: 12) {
                    Image(systemName: locked ? "exclamationmark.octagon.fill" : "exclamationmark.shield.fill")
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(locked ? IOSTheme.bear : IOSTheme.warning)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(locked ? "风控防火墙已锁定新开仓 / 急停" : "风控预警：\(riskState.uppercased())")
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                        Text("点击立即进入风控台核查或解除")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .iosCard(accentBorder: (locked ? IOSTheme.bear : IOSTheme.warning).opacity(0.65), padding: 14)
            }
            .buttonStyle(.plain)
        )
    }

    // MARK: - Mode-Aware Hero Equity Card + Interactive Swift Charts Curve

    private var heroEquityCard: some View {
        let equity = activeEquity
        let unrealized = activeUnrealizedPnl
        let realizedOrDaily = activeRealizedOrDailyPnl
        let cashAvailable = activeAvailableCash
        let chartAccent = env.gainColor(for: realizedOrDaily + unrealized)

        return VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                IOSSectionLabel(text: env.accountMode == .paper ? "Paper Total Equity" : "Account Equity")
                Text(IOSTheme.formatUSD(equity))
                    .font(IOSTheme.heroNumber)
                    .foregroundStyle(IOSTheme.platinum)
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }

            HStack(spacing: 10) {
                metricCell(
                    title: "浮动盈亏",
                    value: IOSTheme.formatUSD(unrealized, signed: true),
                    color: env.gainColor(for: unrealized)
                )
                metricCell(
                    title: env.accountMode == .paper ? "已实现盈亏" : "今日盈亏",
                    value: env.accountMode == .paper
                        ? IOSTheme.formatUSD(realizedOrDaily, signed: true)
                        : IOSTheme.formatPct(overviewBFF?.account.todayPnlPct ?? 0),
                    color: env.gainColor(for: env.accountMode == .paper ? realizedOrDaily : (overviewBFF?.account.todayPnlPct ?? 0))
                )
                metricCell(
                    title: "可用资金",
                    value: IOSTheme.formatUSD(cashAvailable),
                    color: IOSTheme.text
                )
            }

            IOSInteractiveEquityChart(
                points: Array(equityPoints.suffix(30)),
                usePaper: env.accountMode == .paper,
                accentColor: chartAccent
            )
        }
        .iosCard(accentBorder: env.accountMode.accentColor.opacity(0.35))
    }

    private func metricCell(title: String, value: String, color: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(IOSTheme.monoLabel)
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(.system(size: 13, weight: .bold, design: .monospaced))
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

    // MARK: - Live Market Ticker Strip (Tap -> Native K-Line Detail)

    private var liveTapeStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(marketTape.prefix(10)) { tick in
                    Button {
                        env.inspectSymbol(tick.symbol)
                    } label: {
                        HStack(spacing: 6) {
                            Text(tick.symbol.replacingOccurrences(of: "/USDT", with: ""))
                                .font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            if let last = tick.last {
                                Text(IOSTheme.formatPrice(last))
                                    .font(.system(size: 11.5, design: .monospaced))
                                    .foregroundStyle(IOSTheme.textSecondary)
                                    .monospacedDigit()
                            }
                            if let pct = tick.changePct {
                                Text(IOSTheme.formatPct(pct))
                                    .font(.system(size: 11, weight: .bold, design: .monospaced))
                                    .foregroundStyle(env.gainColor(for: pct))
                                    .monospacedDigit()
                            }
                        }
                        .padding(.horizontal, 11)
                        .padding(.vertical, 7)
                        .background(IOSTheme.card)
                        .overlay(Capsule().stroke(IOSTheme.border, lineWidth: 1))
                        .clipShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    // MARK: - Active Positions Preview (Tap -> Symbol K-Line + SL/TP Lines)

    private var positionsPreviewCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                IOSSectionLabel(text: "Active Positions · 点入 K 线")
                Spacer()
                Button("交易台 (\(activeOpenCount))") {
                    env.selectedTab = .trade
                }
                .font(IOSTheme.mono)
                .foregroundStyle(env.accountMode.accentColor)
            }

            if env.accountMode == .paper {
                let openPaper = paperPositions.filter { $0.status == "open" }
                if openPaper.isEmpty {
                    emptyPositionsRow
                } else {
                    ForEach(openPaper.prefix(4)) { pos in
                        Button {
                            env.inspectSymbol(
                                pos.symbol,
                                entryPrice: pos.entryPrice,
                                stopLoss: pos.stopLoss,
                                takeProfit: pos.takeProfit
                            )
                        } label: {
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    Text(pos.symbol)
                                        .font(.system(size: 15, weight: .bold, design: .monospaced))
                                        .foregroundStyle(IOSTheme.text)
                                    ObsidianPill(
                                        text: pos.side.uppercased(),
                                        color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                    )
                                    Spacer()
                                    VStack(alignment: .trailing, spacing: 1) {
                                        Text(IOSTheme.formatUSD(pos.pnlUsdt, signed: true))
                                            .font(IOSTheme.monoMetric)
                                            .foregroundStyle(env.gainColor(for: pos.pnlUsdt))
                                            .monospacedDigit()
                                        Text(IOSTheme.formatPct(pos.pnlPct))
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(env.gainColor(for: pos.pnlPct))
                                            .monospacedDigit()
                                    }
                                }
                                IOSSLTPProgressBar(
                                    entry: pos.entryPrice,
                                    current: pos.currentPrice,
                                    stopLoss: pos.stopLoss,
                                    takeProfit: pos.takeProfit,
                                    side: pos.side
                                )
                            }
                            .padding(12)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                    }
                }
            } else {
                if livePositions.isEmpty {
                    emptyPositionsRow
                } else {
                    ForEach(livePositions.prefix(4)) { pos in
                        Button {
                            env.inspectSymbol(
                                pos.symbol,
                                entryPrice: pos.avgEntryPrice,
                                stopLoss: pos.stopLoss,
                                takeProfit: nil
                            )
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 6) {
                                        Text(pos.symbol)
                                            .font(.system(size: 15, weight: .bold, design: .monospaced))
                                            .foregroundStyle(IOSTheme.text)
                                        ObsidianPill(
                                            text: pos.side.uppercased(),
                                            color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                        )
                                    }
                                    Text("现价 \(IOSTheme.formatPrice(pos.currentPrice)) · 均价 \(IOSTheme.formatPrice(pos.avgEntryPrice))")
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.textMuted)
                                        .monospacedDigit()
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: 1) {
                                    Text(IOSTheme.formatUSD(pos.unrealizedPnl, signed: true))
                                        .font(IOSTheme.monoMetric)
                                        .foregroundStyle(env.gainColor(for: pos.unrealizedPnl))
                                        .monospacedDigit()
                                    Text(IOSTheme.formatPct(pos.unrealizedPnlPct))
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(env.gainColor(for: pos.unrealizedPnlPct))
                                        .monospacedDigit()
                                }
                            }
                            .padding(12)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .iosCard()
    }

    private var emptyPositionsRow: some View {
        HStack {
            Text("当前模式下暂无活跃持仓")
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Button("+ 快捷下单") {
                env.openQuickOrder(symbol: "BTC/USDT")
            }
            .font(.system(size: 12, weight: .semibold))
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(env.accountMode.accentColor.opacity(0.16))
            .foregroundStyle(env.accountMode.accentColor)
            .clipShape(Capsule())
        }
        .padding(.vertical, 4)
    }

    // MARK: - Running Bots Heartbeat Strip

    private var runningBotsStrip: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Strategy Deployments")
                Spacer()
                let running = deployments.filter { $0.status.lowercased() == "running" }.count
                Text("\(running) 运行中 / \(deployments.count) 总计")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(running > 0 ? IOSTheme.bull : IOSTheme.textMuted)
            }

            if deployments.isEmpty {
                Text("暂无托管策略，可在 Web 策略工坊部署后在此启停。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 10) {
                        ForEach(deployments.prefix(8)) { dep in
                            let isRunning = dep.status.lowercased() == "running"
                            Button { env.selectedTab = .trade } label: {
                                HStack(spacing: 8) {
                                    Circle()
                                        .fill(isRunning ? IOSTheme.bull : IOSTheme.warning)
                                        .frame(width: 7, height: 7)
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(dep.name)
                                            .font(.system(size: 13, weight: .semibold))
                                            .foregroundStyle(IOSTheme.text)
                                            .lineLimit(1)
                                        Text("\(dep.symbols.first ?? "—") · \(dep.brokerProvider.uppercased())")
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textMuted)
                                    }
                                }
                                .padding(.horizontal, 12)
                                .padding(.vertical, 9)
                                .background(IOSTheme.surface)
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10)
                                        .stroke(isRunning ? IOSTheme.bull.opacity(0.3) : IOSTheme.border, lineWidth: 1)
                                )
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .iosCard()
    }

    // MARK: - Signals & AI Briefs Callout

    private var signalsCalloutCard: some View {
        Button {
            env.selectedTab = .signals
        } label: {
            HStack(spacing: 12) {
                Image(systemName: "sparkles")
                    .font(.system(size: 18, weight: .bold))
                    .foregroundStyle(IOSTheme.accent)
                    .frame(width: 38, height: 38)
                    .background(IOSTheme.accent.opacity(0.14))
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                VStack(alignment: .leading, spacing: 3) {
                    Text("AI 研报 · 信号审批 · 价格告警")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                    Text(env.unreadSignalsCount > 0 ? "有 \(env.unreadSignalsCount) 条活跃信号待处理，点击进入决策队列" : "发起 V5 多智体深度研判或管理告警")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(IOSTheme.textMuted)
            }
            .iosCard(accentBorder: IOSTheme.accent.opacity(0.32), padding: 14)
        }
        .buttonStyle(.plain)
    }

    // MARK: - Computed Mode Values

    private var activeEquity: Double {
        if env.accountMode == .paper {
            return paperAccount?.equity ?? cachedSnapshot?.equity ?? 0
        }
        return overviewBFF?.account.equity ?? cachedSnapshot?.equity ?? 0
    }

    private var activeUnrealizedPnl: Double {
        if env.accountMode == .paper {
            return paperAccount?.unrealizedPnl ?? cachedSnapshot?.unrealizedPnl ?? 0
        }
        return livePositions.reduce(0) { $0 + $1.unrealizedPnl }
    }

    private var activeRealizedOrDailyPnl: Double {
        if env.accountMode == .paper {
            return paperAccount?.realizedPnl ?? cachedSnapshot?.dailyPnl ?? 0
        }
        return (overviewBFF?.account.equity ?? 0) * ((overviewBFF?.account.todayPnlPct ?? 0) / 100.0)
    }

    private var activeAvailableCash: Double {
        if env.accountMode == .paper {
            return paperAccount?.buyingPower ?? 0
        }
        return overviewBFF?.account.equity ?? 0
    }

    private var activeOpenCount: Int {
        if env.accountMode == .paper {
            return paperPositions.filter { $0.status == "open" }.count
        }
        return livePositions.count
    }

    // MARK: - Parallel Load

    private func loadAll() async {
        isLoading = true
        errorMessage = nil

        async let paperAccTask = try? api.getPaperAccount()
        async let paperPosTask = try? api.getPaperPositions(refresh: true)
        async let overviewTask = try? APIOverview(client: env.client).getDashboard()
        async let execTask = try? APIExecutionBFF(client: env.client).getOrdersPositions()
        async let riskTask = try? APIRiskBFF(client: env.client).getOverview()
        async let depTask = try? api.getDeployments()
        async let sigTask = try? api.getSignals(limit: 25)
        async let journalTask = try? api.getJournalOverview(accountMode: env.accountMode.rawValue)
        async let tapeTask = try? api.getMarketTape()

        let pAcc = await paperAccTask
        let pPos = await paperPosTask
        let ov = await overviewTask
        let ex = await execTask
        let rk = await riskTask
        let deps = await depTask
        let sigs = await sigTask
        let jrn = await journalTask
        let tp = await tapeTask

        if let pAcc { paperAccount = pAcc }
        if let pPos { paperPositions = pPos }
        if let ov { overviewBFF = ov }
        if let ex { livePositions = ex.positions }
        if let rk { riskOverview = rk }
        if let deps { deployments = deps }
        if let tp { marketTape = tp }
        if let sigs {
            env.unreadSignalsCount = sigs.filter {
                let st = $0.status.lowercased()
                return st == "pending" || st == "active" || st == "new"
            }.count
        }
        if let jrn {
            equityPoints = jrn.equityCurve
        }

        let gotAnyData = pAcc != nil || ov != nil || rk != nil
        if gotAnyData {
            lastSynced = Date()
            env.savePulseSnapshot(
                IOSPulseCacheSnapshot(
                    accountMode: env.accountMode.rawValue,
                    equity: activeEquity,
                    dailyPnl: activeRealizedOrDailyPnl,
                    unrealizedPnl: activeUnrealizedPnl,
                    openPositionsCount: activeOpenCount,
                    riskState: rk?.state ?? ov?.risk.globalState ?? "normal",
                    savedAt: Date()
                )
            )
            let totalPnl = activeUnrealizedPnl + activeRealizedOrDailyPnl
            let wr = paperAccount?.winRatePct.map { String(format: "%.0f%%", $0) } ?? "—"
            shareImageURL = IOSPerformanceCardExporter.renderPNG(
                modeLabel: env.accountMode.shortLabel,
                equityText: IOSTheme.formatUSD(activeEquity),
                pnlText: IOSTheme.formatUSD(totalPnl, signed: true),
                pnlPositive: totalPnl >= 0,
                openCount: activeOpenCount,
                winRateText: wr
            )

            // Sync running Dynamic Island Live Activity automatically
            let (topSym, topPct) = topMoverSymbolAndPct
            await env.liveActivityManager.updateIfRunning(
                equity: activeEquity,
                unrealizedPnl: activeUnrealizedPnl,
                unrealizedPnlPct: activeEquity > 0 ? (activeUnrealizedPnl / activeEquity * 100) : 0,
                openPositions: activeOpenCount,
                topSymbol: topSym,
                topSymbolPnlPct: topPct,
                riskState: rk?.state ?? ov?.risk.globalState ?? "normal",
                isLocked: rk?.emergencyLocked ?? false
            )
        } else {
            errorMessage = "无法连接到服务端 \(env.apiBaseURL.host ?? env.apiBaseURL.absoluteString)"
        }
        isLoading = false
    }

    private var topMoverSymbolAndPct: (String, Double) {
        if env.accountMode == .paper {
            let open = paperPositions.filter { $0.status == "open" }
            if let best = open.max(by: { abs($0.pnlPct) < abs($1.pnlPct) }) {
                return (best.symbol, best.pnlPct)
            }
        } else if let best = livePositions.max(by: { abs($0.unrealizedPnlPct) < abs($1.unrealizedPnlPct) }) {
            return (best.symbol, best.unrealizedPnlPct)
        }
        return ("", 0)
    }

    private func toggleDynamicIsland() async {
        if env.liveActivityManager.isActive {
            await env.liveActivityManager.stopAll()
        } else {
            let (topSym, topPct) = topMoverSymbolAndPct
            await env.liveActivityManager.startOrUpdate(
                accountMode: env.accountMode.shortLabel,
                equity: activeEquity,
                unrealizedPnl: activeUnrealizedPnl,
                unrealizedPnlPct: activeEquity > 0 ? (activeUnrealizedPnl / activeEquity * 100) : 0,
                openPositions: activeOpenCount,
                topSymbol: topSym,
                topSymbolPnlPct: topPct,
                riskState: riskOverview?.state ?? overviewBFF?.risk.globalState ?? "normal",
                isLocked: riskOverview?.emergencyLocked ?? false
            )
        }
    }
}

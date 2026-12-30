import SwiftUI

/// Refined Flagship Pulse Cockpit (态势):
/// Apple Stocks / OKX Pro restraint — hero equity & interactive curve directly on deep OLED,
/// native iOS 26 Liquid Glass navigation toolbar, matte data cards separated by 0.5pt hairlines.
struct IOSPulseView: View {
    @Bindable var env: IOSAppEnvironment
    @Environment(\.scenePhase) private var scenePhase

    @State private var paperAccount: IOSPaperAccountSummary?
    @State private var paperPositions: [IOSPaperPositionItem] = []
    @State private var overviewBFF: DashboardBFFResponse?
    @State private var livePositions: [PositionBFFResponse] = []
    @State private var deployments: [IOSMobileDeployment] = []
    @State private var equityPoints: [IOSJournalEquityPoint] = []
    @State private var riskOverview: RiskOverviewBFFResponse?
    @State private var cachedSnapshot: IOSPulseCacheSnapshot?
    @State private var shareImageURL: URL?

    @State private var selectedTF: String = "30D"
    @State private var marketFilter: String = "all"
    @State private var isLoading = false
    @State private var lastSynced: Date?
    @State private var errorMessage: String?

    private let timeframes = ["24H", "7D", "30D", "ALL"]
    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 22) {
                        if let alertBanner = riskOrDegradedBanner {
                            alertBanner
                        }

                        heroEquitySection
                        gaugesStripCard
                        activePositionsSection
                        commandPulseSection

                        if let liveMsg = env.liveActivityManager.statusMessage {
                            Text(liveMsg)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .padding(.horizontal, 4)
                        }

                        if let errorMessage {
                            Text(errorMessage)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.4), padding: 12)
                        }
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
            .navigationTitle("态势")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        IOSHaptics.lightTap()
                        env.showProfileSheet = true
                    } label: {
                        Image(systemName: "person.crop.circle")
                            .font(.system(size: 18, weight: .medium))
                    }
                    .accessibilityLabel("设置")
                }

                ToolbarItem(placement: .principal) {
                    IOSAccountModeStrip(mode: env.accountMode) { target in
                        env.switchAccountMode(to: target)
                    }
                }

                ToolbarItem(placement: .topBarTrailing) {
                    HStack(spacing: 12) {
                        Button {
                            Task { await toggleDynamicIsland() }
                        } label: {
                            Image(systemName: env.liveActivityManager.isActive ? "record.circle.fill" : "platter.filled.top.iphone")
                                .font(.system(size: 16, weight: .medium))
                                .foregroundStyle(env.liveActivityManager.isActive ? IOSTheme.bull : env.accountMode.accentColor)
                        }
                        .accessibilityLabel("灵动岛实况")

                        if let shareImageURL {
                            ShareLink(item: shareImageURL) {
                                Image(systemName: "square.and.arrow.up")
                                    .font(.system(size: 15, weight: .medium))
                            }
                        }
                    }
                }
            }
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

    // MARK: - 1. Hero Equity & Interactive Curve (Directly on Deep OLED — Robinhood / Apple Stocks Style)

    private var heroEquitySection: some View {
        let equity = activeEquity
        let unrealized = activeUnrealizedPnl
        let realizedOrDaily = activeRealizedOrDailyPnl
        let totalDelta = unrealized + realizedOrDaily
        let chartAccent = env.gainColor(for: totalDelta)
        let bp = paperAccount?.marginBuyingPower2x ?? activeAvailableCash

        return VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    Circle()
                        .fill(wsStatusColor)
                        .frame(width: 6, height: 6)
                    Text("\(env.accountMode.displayName) · \(syncLabel)")
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                }

                Text(IOSTheme.formatUSD(equity))
                    .font(IOSTheme.heroNumber)
                    .foregroundStyle(IOSTheme.platinum)
                    .monospacedDigit()
                    .contentTransition(.numericText())
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)

                HStack(spacing: 10) {
                    Text("浮动 \(IOSTheme.formatUSD(unrealized, signed: true))")
                        .font(.system(size: 13.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(env.gainColor(for: unrealized))
                        .monospacedDigit()

                    Text("·")
                        .foregroundStyle(IOSTheme.textMuted)

                    Text("2x 购买力 \(IOSTheme.formatUSD(bp))")
                        .font(.system(size: 12.5, design: .monospaced))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .monospacedDigit()
                }
            }

            IOSInteractiveEquityChart(
                points: slicedEquityPoints,
                usePaper: env.accountMode == .paper,
                accentColor: chartAccent
            )

            HStack(spacing: 6) {
                ForEach(timeframes, id: \.self) { tf in
                    let active = selectedTF == tf
                    Button(tf) {
                        IOSHaptics.selection()
                        selectedTF = tf
                    }
                    .font(.system(size: 12, weight: active ? .semibold : .medium, design: .monospaced))
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(active ? Color.white.opacity(0.12) : Color.clear, in: Capsule())
                    .foregroundStyle(active ? IOSTheme.platinum : IOSTheme.textMuted)
                }
                Spacer()
            }
        }
    }

    private var wsStatusColor: Color {
        if env.realtimeSocket.state == .connected { return IOSTheme.bull }
        if errorMessage != nil { return IOSTheme.bear }
        return IOSTheme.accent
    }

    private var syncLabel: String {
        if env.realtimeSocket.state == .connected { return "实时通道" }
        if isLoading { return "同步中" }
        if let lastSynced {
            let secs = Int(Date().timeIntervalSince(lastSynced))
            if secs < 20 { return "已同步" }
            if secs < 60 { return "\(secs)秒前" }
            return "\(secs / 60)分钟前"
        }
        return "待连接"
    }

    private var slicedEquityPoints: [IOSJournalEquityPoint] {
        switch selectedTF {
        case "24H": return Array(equityPoints.suffix(5))
        case "7D": return Array(equityPoints.suffix(10))
        case "30D": return Array(equityPoints.suffix(30))
        default: return equityPoints
        }
    }

    // MARK: - 2. Unified Precision Gauges Card (Single Matte Surface, Zero Nested Cards)

    private var gaugesStripCard: some View {
        let equity = max(activeEquity, 1.0)
        let usedMargin = paperAccount?.usedMargin ?? livePositions.reduce(0) { $0 + abs($1.unrealizedPnl) }
        let utilRatio = min(max(usedMargin / equity, 0), 1)
        let ddPct = abs(equityPoints.last?.drawdownPct ?? 0)
        let riskRatio = min(max(ddPct / 3.0, 0.05), 1.0)
        let winRate = paperAccount?.winRatePct ?? 0
        let winRatio = min(max(winRate / 100.0, 0.05), 1.0)
        let riskColor = riskRatio > 0.7 ? IOSTheme.bear : (riskRatio > 0.4 ? IOSTheme.warning : IOSTheme.bull)

        return HStack(spacing: 0) {
            IOSRadialGaugeCard(
                progress: utilRatio,
                valueText: "\(Int((utilRatio * 100).rounded()))%",
                title: "资金利用率",
                subtitle: "杠杆已就绪",
                accent: env.accountMode.accentColor
            )
            Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 64)
            IOSRadialGaugeCard(
                progress: riskRatio,
                valueText: String(format: "%.2f%%", ddPct),
                title: "日回撤温度",
                subtitle: "上限 3.0%",
                accent: riskColor
            )
            Rectangle().fill(IOSTheme.hairline).frame(width: 0.5, height: 64)
            IOSRadialGaugeCard(
                progress: winRatio,
                valueText: winRate > 0 ? String(format: "%.0f%%", winRate) : "—",
                title: "综合胜率",
                subtitle: "\(paperAccount?.closedCount ?? 0) 笔已结",
                accent: IOSTheme.info
            )
        }
        .iosCard(padding: 6)
    }

    // MARK: - 3. Active Positions Section (Clean Filter Pills + Flat Hairline List)

    private var activePositionsSection: some View {
        let buckets = computeMarketBuckets()

        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("在途持仓")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(activeOpenCount) 笔")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            // Clean scrollable market filter strip (never squeezed)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    filterChip(id: "all", label: "全部", pnl: activeUnrealizedPnl)
                    filterChip(id: "crypto", label: "Crypto", pnl: buckets.cryptoPnl)
                    filterChip(id: "us_stock", label: "美股", pnl: buckets.usPnl)
                    filterChip(id: "a_share", label: "A股", pnl: buckets.cnPnl)
                }
            }

            VStack(spacing: 0) {
                if env.accountMode == .paper {
                    let openPaper = paperPositions.filter { pos in
                        pos.status == "open" && (marketFilter == "all" || IOSAppEnvironment.inferMarket(for: pos.symbol) == marketFilter)
                    }
                    if openPaper.isEmpty {
                        emptyPositionsRow
                    } else {
                        ForEach(Array(openPaper.prefix(6).enumerated()), id: \.element.id) { idx, pos in
                            Button {
                                env.inspectSymbol(
                                    pos.symbol,
                                    entryPrice: pos.entryPrice,
                                    stopLoss: pos.stopLoss,
                                    takeProfit: pos.takeProfit
                                )
                            } label: {
                                VStack(alignment: .leading, spacing: 10) {
                                    HStack(alignment: .top) {
                                        VStack(alignment: .leading, spacing: 3) {
                                            HStack(spacing: 6) {
                                                Text(pos.symbol)
                                                    .font(.system(size: 15, weight: .semibold, design: .monospaced))
                                                    .foregroundStyle(IOSTheme.platinum)
                                                ObsidianPill(
                                                    text: pos.side.lowercased() == "short" ? "空" : "多",
                                                    color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                                )
                                            }
                                            Text(formatAttributionTag(pos.sourceType))
                                                .font(.system(size: 11.5))
                                                .foregroundStyle(IOSTheme.textMuted)
                                        }
                                        Spacer()
                                        VStack(alignment: .trailing, spacing: 2) {
                                            Text(IOSTheme.formatUSD(pos.pnlUsdt, signed: true))
                                                .font(.system(size: 15, weight: .semibold, design: .monospaced))
                                                .foregroundStyle(env.gainColor(for: pos.pnlUsdt))
                                                .monospacedDigit()
                                            Text(IOSTheme.formatPct(pos.pnlPct))
                                                .font(.system(size: 11.5, design: .monospaced))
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
                                .padding(.vertical, 13)
                            }
                            .buttonStyle(.plain)

                            if idx < min(openPaper.count, 6) - 1 {
                                IOSHairlineDivider()
                            }
                        }
                    }
                } else {
                    let filteredLive = livePositions.filter {
                        marketFilter == "all" || IOSAppEnvironment.inferMarket(for: $0.symbol) == marketFilter
                    }
                    if filteredLive.isEmpty {
                        emptyPositionsRow
                    } else {
                        ForEach(Array(filteredLive.prefix(6).enumerated()), id: \.element.id) { idx, pos in
                            Button {
                                env.inspectSymbol(pos.symbol, entryPrice: pos.avgEntryPrice, stopLoss: pos.stopLoss, takeProfit: nil)
                            } label: {
                                HStack {
                                    VStack(alignment: .leading, spacing: 3) {
                                        HStack(spacing: 6) {
                                            Text(pos.symbol)
                                                .font(.system(size: 15, weight: .semibold, design: .monospaced))
                                                .foregroundStyle(IOSTheme.platinum)
                                            ObsidianPill(
                                                text: pos.side.lowercased() == "short" ? "空" : "多",
                                                color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                            )
                                        }
                                        Text("现价 \(IOSTheme.formatPrice(pos.currentPrice)) · 均价 \(IOSTheme.formatPrice(pos.avgEntryPrice))")
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textMuted)
                                    }
                                    Spacer()
                                    VStack(alignment: .trailing, spacing: 2) {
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
                                .padding(.vertical, 13)
                            }
                            .buttonStyle(.plain)

                            if idx < min(filteredLive.count, 6) - 1 {
                                IOSHairlineDivider()
                            }
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
        }
    }

    private func filterChip(id: String, label: String, pnl: Double) -> some View {
        let selected = marketFilter == id
        return Button {
            IOSHaptics.selection()
            marketFilter = id
        } label: {
            HStack(spacing: 6) {
                Text(label)
                    .font(.system(size: 12.5, weight: selected ? .semibold : .medium))
                    .foregroundStyle(selected ? IOSTheme.platinum : IOSTheme.textSecondary)
                if pnl != 0 {
                    Text(IOSTheme.formatUSD(pnl, signed: true))
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .foregroundStyle(env.gainColor(for: pnl))
                        .monospacedDigit()
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(selected ? Color.white.opacity(0.12) : IOSTheme.card, in: Capsule())
            .overlay(Capsule().stroke(selected ? Color.white.opacity(0.24) : IOSTheme.border, lineWidth: 0.6))
        }
        .buttonStyle(.plain)
    }

    private var emptyPositionsRow: some View {
        HStack {
            Text("当前暂无在途持仓")
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Button("查看机会") {
                env.selectedTab = .opportunities
            }
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(env.accountMode.accentColor)
        }
        .padding(.vertical, 16)
    }

    // MARK: - 4. Unified Live Command Strip (Strategy Heartbeat + Opportunities)

    private var commandPulseSection: some View {
        let runningCount = deployments.filter {
            let st = $0.status.lowercased()
            return st == "running" || st == "active"
        }.count

        return VStack(spacing: 0) {
            Button {
                IOSHaptics.lightTap()
                env.selectedTab = .strategies
            } label: {
                HStack(spacing: 12) {
                    ALVectorIcon(kind: .reticle, size: 18, color: IOSTheme.bull)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("策略引擎")
                            .font(.system(size: 14.5, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Text(runningCount > 0 ? "\(runningCount) 个策略持续运行中" : "查看策略过程与历史落袋")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    IOSMiniECGWaveView(color: runningCount > 0 ? IOSTheme.bull : IOSTheme.accent, isRunning: true)
                        .frame(width: 58, height: 22)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.vertical, 14)
            }
            .buttonStyle(.plain)

            IOSHairlineDivider()

            Button {
                IOSHaptics.lightTap()
                env.selectedTab = .opportunities
            } label: {
                HStack(spacing: 12) {
                    ALVectorIcon(kind: .starIntel, size: 18, color: IOSTheme.info)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("机会与快讯时间线")
                            .font(.system(size: 14.5, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Text(env.unreadSignalsCount > 0 ? "\(env.unreadSignalsCount) 条机会待决策 · AI 已整理快讯" : "操盘雷达与 AI 情报官实时汇总")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    if env.unreadSignalsCount > 0 {
                        ObsidianPill(text: "\(env.unreadSignalsCount)", color: env.accountMode.accentColor)
                    }
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .padding(.vertical, 14)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 16)
        .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
    }

    // MARK: - Risk Alert Banner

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
                    ALVectorIcon(kind: .shieldCheck, size: 18, color: locked ? IOSTheme.bear : IOSTheme.warning)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(locked ? "风控防火墙已锁定新开仓" : "风控预警：\(riskState.uppercased())")
                            .font(.system(size: 13.5, weight: .semibold))
                            .foregroundStyle(IOSTheme.text)
                        Text("轻点进入风控盾核查")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .iosCard(accentBorder: (locked ? IOSTheme.bear : IOSTheme.warning).opacity(0.55), padding: 14)
            }
            .buttonStyle(.plain)
        )
    }

    // MARK: - Helpers & Data Loading

    private func formatAttributionTag(_ raw: String?) -> String {
        guard let raw, !raw.isEmpty else { return "量化策略持仓" }
        if raw.hasPrefix("unified_paper:") {
            let parts = raw.split(separator: ":").dropFirst().joined(separator: " · ")
            return "量化跟单 · \(parts.uppercased())"
        }
        return raw
    }

    private func computeMarketBuckets() -> (cryptoPnl: Double, usPnl: Double, cnPnl: Double) {
        var cp = 0.0, up = 0.0, ap = 0.0
        if env.accountMode == .paper {
            for pos in paperPositions where pos.status == "open" {
                switch IOSAppEnvironment.inferMarket(for: pos.symbol) {
                case "crypto": cp += pos.pnlUsdt
                case "a_share": ap += pos.pnlUsdt
                default: up += pos.pnlUsdt
                }
            }
        } else {
            for pos in livePositions {
                switch IOSAppEnvironment.inferMarket(for: pos.symbol) {
                case "crypto": cp += pos.unrealizedPnl
                case "a_share": ap += pos.unrealizedPnl
                default: up += pos.unrealizedPnl
                }
            }
        }
        return (cp, up, ap)
    }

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

        let pAcc = await paperAccTask
        let pPos = await paperPosTask
        let ov = await overviewTask
        let ex = await execTask
        let rk = await riskTask
        let deps = await depTask
        let sigs = await sigTask
        let jrn = await journalTask

        if let pAcc { paperAccount = pAcc }
        if let pPos { paperPositions = pPos }
        if let ov { overviewBFF = ov }
        if let ex { livePositions = ex.positions }
        if let rk { riskOverview = rk }
        if let deps { deployments = deps }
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
                modeLabel: env.accountMode.codeLabel,
                equityText: IOSTheme.formatUSD(activeEquity),
                pnlText: IOSTheme.formatUSD(totalPnl, signed: true),
                pnlPositive: totalPnl >= 0,
                openCount: activeOpenCount,
                winRateText: wr
            )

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

    private func toggleDynamicIsland() async {
        if env.liveActivityManager.isActive {
            await env.liveActivityManager.stopAll()
        } else {
            let (topSym, topPct) = topMoverSymbolAndPct
            await env.liveActivityManager.startOrUpdate(
                accountMode: env.accountMode.codeLabel,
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

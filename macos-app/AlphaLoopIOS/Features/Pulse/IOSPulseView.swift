import SwiftUI

/// Flagship Quant Command Cockpit (态势总控):
/// OKX-style Dual Mode Switch + Multi-Timeframe Velocity Equity Curve +
/// 3 Precision Radial Gauges + Multi-Market Allocation Bar +
/// Attributed Active Positions + Live ECG / AI Intel Command Dock.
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
    @State private var marketFilter: String = "all" // all | crypto | us_stock | a_share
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
                    VStack(alignment: .leading, spacing: 13) {
                        topBar
                        cockpitHeaderRow

                        if let alertBanner = riskOrDegradedBanner {
                            alertBanner
                        }

                        heroVelocityEquityCard
                        precisionGaugesRow
                        multiMarketAllocationCard
                        activePositionsMatrixCard
                        dualCommandPulseDock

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
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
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

    // MARK: - Top Bar & OKX-Style Paper <-> Live Switcher

    private var topBar: some View {
        HStack(spacing: 10) {
            Button {
                IOSHaptics.lightTap()
                env.showProfileSheet = true
            } label: {
                ZStack {
                    Circle()
                        .fill(Color.white.opacity(0.08))
                        .overlay(Circle().stroke(Color.white.opacity(0.22), lineWidth: 1))
                    Image(systemName: "person.fill")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                }
                .frame(width: 34, height: 34)
            }
            .accessibilityLabel("设置")

            VStack(alignment: .leading, spacing: 1) {
                Text("ALPHALOOP")
                    .font(.system(size: 12.5, weight: .heavy, design: .rounded))
                    .tracking(1.0)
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

            IOSAccountModeStrip(mode: env.accountMode) { target in
                env.switchAccountMode(to: target)
            }
        }
    }

    private var wsStatusColor: Color {
        if env.realtimeSocket.state == .connected { return IOSTheme.bull }
        if errorMessage != nil { return IOSTheme.bear }
        return IOSTheme.warning
    }

    private var cockpitHeaderRow: some View {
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
                        HStack(spacing: 5) {
                            Circle()
                                .fill(env.liveActivityManager.isActive ? IOSTheme.bull : env.accountMode.accentColor)
                                .frame(width: 6, height: 6)
                            Text(env.liveActivityManager.isActive ? "灵动岛运行中" : "开启灵动岛")
                                .font(.system(size: 11, weight: .bold))
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .foregroundStyle(env.liveActivityManager.isActive ? IOSTheme.bull : env.accountMode.accentColor)
                        .liquidGlassCapsule(
                            tint: env.liveActivityManager.isActive ? IOSTheme.bull : env.accountMode.accentColor,
                            interactive: true
                        )
                    }
                    .buttonStyle(.plain)

                    if let shareImageURL {
                        ShareLink(item: shareImageURL) {
                            Image(systemName: "square.and.arrow.up")
                                .font(.system(size: 12.5, weight: .semibold))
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

    // MARK: - Conditional Risk Alert Banner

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
                    ALVectorIcon(
                        kind: .shieldCheck,
                        size: 20,
                        lineWidth: 2,
                        color: locked ? IOSTheme.bear : IOSTheme.warning
                    )
                    VStack(alignment: .leading, spacing: 2) {
                        Text(locked ? "风控防火墙已锁定新开仓 / 急停" : "风控预警：\(riskState.uppercased())")
                            .font(.system(size: 13.5, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                        Text("点击立即进入风控盾核查或解除")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .iosCard(accentBorder: (locked ? IOSTheme.bear : IOSTheme.warning).opacity(0.65), padding: 13)
            }
            .buttonStyle(.plain)
        )
    }

    // MARK: - 1. Hero Velocity Equity Card with Timeframe Selector

    private var heroVelocityEquityCard: some View {
        let equity = activeEquity
        let unrealized = activeUnrealizedPnl
        let realizedOrDaily = activeRealizedOrDailyPnl
        let totalDelta = unrealized + realizedOrDaily
        let chartAccent = env.gainColor(for: totalDelta)
        let filteredCurve = slicedEquityPoints

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: env.accountMode == .paper ? "PAPER QUANT EQUITY" : "LIVE QUANT EQUITY")
                Spacer()
                ObsidianPill(
                    text: "浮动 \(IOSTheme.formatUSD(unrealized, signed: true))",
                    color: env.gainColor(for: unrealized)
                )
            }

            Text(IOSTheme.formatUSD(equity))
                .font(IOSTheme.heroNumber)
                .foregroundStyle(IOSTheme.platinum)
                .monospacedDigit()
                .contentTransition(.numericText())
                .lineLimit(1)
                .minimumScaleFactor(0.7)

            IOSInteractiveEquityChart(
                points: filteredCurve,
                usePaper: env.accountMode == .paper,
                accentColor: chartAccent
            )

            HStack {
                HStack(spacing: 4) {
                    ForEach(timeframes, id: \.self) { tf in
                        let active = selectedTF == tf
                        Button(tf) {
                            IOSHaptics.selection()
                            selectedTF = tf
                        }
                        .font(.system(size: 10.5, weight: .bold, design: .monospaced))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4.5)
                        .background(active ? env.accountMode.accentColor : Color.white.opacity(0.06))
                        .foregroundStyle(active ? IOSTheme.onAccent : IOSTheme.textSecondary)
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                    }
                }
                Spacer()
                let bp = paperAccount?.marginBuyingPower2x ?? activeAvailableCash
                Text("2x 购买力 \(IOSTheme.formatUSD(bp))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .monospacedDigit()
            }
        }
        .iosCard(accentBorder: env.accountMode.accentColor.opacity(0.4))
    }

    private var slicedEquityPoints: [IOSJournalEquityPoint] {
        switch selectedTF {
        case "24H": return Array(equityPoints.suffix(5))
        case "7D": return Array(equityPoints.suffix(10))
        case "30D": return Array(equityPoints.suffix(30))
        default: return equityPoints
        }
    }

    // MARK: - 2. Three Precision Quant Radial Gauges

    private var precisionGaugesRow: some View {
        let equity = max(activeEquity, 1.0)
        let usedMargin = paperAccount?.usedMargin ?? livePositions.reduce(0) { $0 + abs($1.unrealizedPnl) }
        let utilRatio = min(max(usedMargin / equity, 0), 1)
        let ddPct = abs(equityPoints.last?.drawdownPct ?? 0)
        let riskRatio = min(max(ddPct / 3.0, 0.06), 1.0)
        let winRate = paperAccount?.winRatePct ?? 0
        let winRatio = min(max(winRate / 100.0, 0.06), 1.0)
        let riskColor = riskRatio > 0.7 ? IOSTheme.bear : (riskRatio > 0.4 ? IOSTheme.warning : IOSTheme.bull)

        return HStack(spacing: 9) {
            IOSRadialGaugeCard(
                progress: utilRatio,
                valueText: "\(Int((utilRatio * 100).rounded()))%",
                title: "资金利用率",
                subtitle: "支持 2x/3x",
                accent: env.accountMode.accentColor
            )
            IOSRadialGaugeCard(
                progress: riskRatio,
                valueText: String(format: "%.2f%%", ddPct),
                title: "日风险温度",
                subtitle: "红线 3.0%",
                accent: riskColor
            )
            IOSRadialGaugeCard(
                progress: winRatio,
                valueText: winRate > 0 ? String(format: "%.0f%%", winRate) : "—",
                title: "综合胜率",
                subtitle: "\(paperAccount?.closedCount ?? 0) 笔已结",
                accent: IOSTheme.info
            )
        }
    }

    // MARK: - 3. Multi-Market Exposure Distribution Bar

    private var multiMarketAllocationCard: some View {
        let buckets = computeMarketBuckets()
        let total = max(buckets.crypto + buckets.us + buckets.cn, 1.0)

        return VStack(alignment: .leading, spacing: 9) {
            HStack {
                IOSSectionLabel(text: "Multi-Market Exposure · 点选筛选")
                Spacer()
                Text("\(activeOpenCount) 活跃仓位")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            GeometryReader { geo in
                HStack(spacing: 3) {
                    Capsule()
                        .fill(IOSTheme.accent)
                        .frame(width: max(12, geo.size.width * (buckets.crypto / total)))
                    Capsule()
                        .fill(IOSTheme.info)
                        .frame(width: max(12, geo.size.width * (buckets.us / total)))
                    Capsule()
                        .fill(IOSTheme.bull)
                        .frame(maxWidth: .infinity)
                }
            }
            .frame(height: 7)

            HStack(spacing: 7) {
                marketFilterChip(id: "all", label: "全部", pnl: activeUnrealizedPnl, accent: env.accountMode.accentColor)
                marketFilterChip(id: "crypto", label: "Crypto", pnl: buckets.cryptoPnl, accent: IOSTheme.accent)
                marketFilterChip(id: "us_stock", label: "美股", pnl: buckets.usPnl, accent: IOSTheme.info)
                marketFilterChip(id: "a_share", label: "A股", pnl: buckets.cnPnl, accent: IOSTheme.bull)
            }
        }
        .iosCard(padding: 13)
    }

    private func marketFilterChip(id: String, label: String, pnl: Double, accent: Color) -> some View {
        let selected = marketFilter == id
        return Button {
            IOSHaptics.selection()
            marketFilter = id
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(label)
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(selected ? accent : IOSTheme.textSecondary)
                Text(IOSTheme.formatUSD(pnl, signed: true))
                    .font(.system(size: 10, weight: .heavy, design: .monospaced))
                    .foregroundStyle(env.gainColor(for: pnl))
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 8)
            .padding(.vertical, 7)
            .background(selected ? accent.opacity(0.15) : IOSTheme.surface)
            .overlay(
                RoundedRectangle(cornerRadius: 10)
                    .stroke(selected ? accent.opacity(0.55) : IOSTheme.border, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
    }

    // MARK: - 4. Attributed Active Positions Matrix

    private var activePositionsMatrixCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Active Positions · 策略归因")
                Spacer()
                Button("看实况剧场") {
                    env.selectedTab = .strategies
                }
                .font(IOSTheme.monoLabel)
                .foregroundStyle(env.accountMode.accentColor)
            }

            if env.accountMode == .paper {
                let openPaper = paperPositions.filter { pos in
                    pos.status == "open" && (marketFilter == "all" || IOSAppEnvironment.inferMarket(for: pos.symbol) == marketFilter)
                }
                if openPaper.isEmpty {
                    emptyPositionsRow
                } else {
                    ForEach(openPaper.prefix(6)) { pos in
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
                                    VStack(alignment: .leading, spacing: 2) {
                                        HStack(spacing: 6) {
                                            Text(pos.symbol)
                                                .font(.system(size: 14.5, weight: .bold, design: .monospaced))
                                                .foregroundStyle(IOSTheme.text)
                                            ObsidianPill(
                                                text: pos.side.uppercased(),
                                                color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                            )
                                        }
                                        Text(formatAttributionTag(pos.sourceType))
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textMuted)
                                    }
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
                            .padding(11)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                        }
                        .buttonStyle(.plain)
                    }
                }
            } else {
                let filteredLive = livePositions.filter {
                    marketFilter == "all" || IOSAppEnvironment.inferMarket(for: $0.symbol) == marketFilter
                }
                if filteredLive.isEmpty {
                    emptyPositionsRow
                } else {
                    ForEach(filteredLive.prefix(6)) { pos in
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
                                            .font(.system(size: 14.5, weight: .bold, design: .monospaced))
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
                            .padding(11)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .iosCard(padding: 13)
    }

    private var emptyPositionsRow: some View {
        HStack {
            Text("当前筛选下暂无在途持仓")
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
            Spacer()
            Button("查看机会流") {
                env.selectedTab = .opportunities
            }
            .font(.system(size: 12, weight: .bold))
            .padding(.horizontal, 11)
            .padding(.vertical, 6)
            .background(env.accountMode.accentColor.opacity(0.16))
            .foregroundStyle(env.accountMode.accentColor)
            .clipShape(Capsule())
        }
        .padding(.vertical, 4)
    }

    // MARK: - 5. Dual Live Pulse Command Dock (ECG Strategy Heartbeat + AI Intel)

    private var dualCommandPulseDock: some View {
        let runningCount = deployments.filter { $0.status.lowercased() == "running" || $0.status.lowercased() == "active" }.count

        return HStack(spacing: 10) {
            Button {
                IOSHaptics.lightTap()
                env.selectedTab = .strategies
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        ALVectorIcon(kind: .reticle, size: 14, color: IOSTheme.bull)
                        Text("策略心电")
                            .font(.system(size: 11, weight: .bold))
                            .foregroundStyle(IOSTheme.bull)
                        Spacer()
                        Text("\(runningCount) RUN")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    IOSMiniECGWaveView(color: runningCount > 0 ? IOSTheme.bull : IOSTheme.accent, isRunning: true)
                        .frame(height: 28)
                }
                .iosCard(accentBorder: IOSTheme.bull.opacity(0.28), padding: 12)
            }
            .buttonStyle(.plain)

            Button {
                IOSHaptics.lightTap()
                env.selectedTab = .opportunities
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        ALVectorIcon(kind: .starIntel, size: 14, color: IOSTheme.info)
                        Text("机会与快讯")
                            .font(.system(size: 11, weight: .bold))
                            .foregroundStyle(IOSTheme.info)
                        Spacer()
                        ObsidianPill(text: "\(env.unreadSignalsCount) 机会", color: IOSTheme.accent)
                    }
                    Text("操盘异动上车 · AI 情报官整理时间线")
                        .font(.system(size: 11))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .lineLimit(2)
                        .frame(height: 28, alignment: .topLeading)
                }
                .iosCard(accentBorder: IOSTheme.info.opacity(0.28), padding: 12)
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: - Helpers & Computed Metrics

    private func formatAttributionTag(_ raw: String?) -> String {
        guard let raw, !raw.isEmpty else { return "策略自动跟踪" }
        if raw.hasPrefix("unified_paper:") {
            let parts = raw.split(separator: ":").dropFirst().joined(separator: " · ")
            return "量化跟单 · \(parts.uppercased())"
        }
        return "归因 · \(raw)"
    }

    private func computeMarketBuckets() -> (crypto: Double, us: Double, cn: Double, cryptoPnl: Double, usPnl: Double, cnPnl: Double) {
        var c = 0.0, u = 0.0, a = 0.0
        var cp = 0.0, up = 0.0, ap = 0.0
        if env.accountMode == .paper {
            for pos in paperPositions where pos.status == "open" {
                switch IOSAppEnvironment.inferMarket(for: pos.symbol) {
                case "crypto": c += pos.sizeUsdt; cp += pos.pnlUsdt
                case "a_share": a += pos.sizeUsdt; ap += pos.pnlUsdt
                default: u += pos.sizeUsdt; up += pos.pnlUsdt
                }
            }
        } else {
            for pos in livePositions {
                let notional = max(100.0, abs(pos.currentPrice * pos.quantity))
                switch IOSAppEnvironment.inferMarket(for: pos.symbol) {
                case "crypto": c += notional; cp += pos.unrealizedPnl
                case "a_share": a += notional; ap += pos.unrealizedPnl
                default: u += notional; up += pos.unrealizedPnl
                }
            }
        }
        if c + u + a == 0 {
            return (1, 1, 1, cp, up, ap)
        }
        return (c, u, a, cp, up, ap)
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

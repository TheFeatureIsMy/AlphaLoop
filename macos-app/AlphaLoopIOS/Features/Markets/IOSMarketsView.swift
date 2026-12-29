import SwiftUI

/// Native Multi-Market Discovery, Whole-Market Scanner & Manipulation Anomaly Radar Tab.
struct IOSMarketsView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var marketScope = "crypto"
    @State private var searchText = ""
    @State private var snapshot: IOSScannerSnapshotResponse?
    @State private var scanHits: [IOSScannerHitItem] = []
    @State private var activePreset: String?
    @State private var radar: IOSRadarOverviewResponse?
    @State private var tape: [IOSMarketTapeItem] = []

    @State private var isLoading = false
    @State private var scanning = false
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    private let markets: [(id: String, label: String)] = [
        ("crypto", "Crypto"),
        ("us_stock", "美股"),
        ("hk_stock", "港股"),
        ("a_share", "A股"),
    ]

    private let scanPresets: [(id: String, label: String, icon: String)] = [
        ("volume_surge", "放量突破", "flame.fill"),
        ("momentum", "强势动量", "arrow.up.right.circle.fill"),
        ("oversold_reversal", "超卖反转", "arrow.uturn.up.circle.fill"),
        ("funding_squeeze", "轧空挤压", "bolt.circle.fill"),
    ]

    private var filteredItems: [IOSScannerMarketItem] {
        let raw = snapshot?.items ?? []
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return raw }
        return raw.filter {
            $0.symbol.lowercased().contains(q)
                || ($0.name?.lowercased().contains(q) ?? false)
                || ($0.sector?.lowercased().contains(q) ?? false)
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        marketScopeBar
                        favoritesQuickStrip

                        if !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                            directSearchJumpCard
                        }

                        if let breadth = snapshot?.breadth {
                            breadthCard(breadth)
                        }

                        wholeMarketScanCard

                        if let cases = radar?.activeCases, !cases.isEmpty {
                            radarAnomalyStrip(cases)
                        }

                        marketListCard

                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 96)
                }
                .refreshable { await loadAll() }
            }
            .navigationTitle("行情与雷达")
            .navigationBarTitleDisplayMode(.large)
            .searchable(text: $searchText, prompt: "搜索任意标的（BTC/USDT、NVDA、0700.HK）")
            .task(id: "\(env.apiBaseURL.absoluteString)-\(marketScope)") {
                await loadAll()
            }
        }
    }

    // MARK: - Market Scope Picker

    private var marketScopeBar: some View {
        Picker("市场", selection: $marketScope) {
            ForEach(markets, id: \.id) { m in
                Text(m.label).tag(m.id)
            }
        }
        .pickerStyle(.segmented)
        .onChange(of: marketScope) { _, _ in
            IOSHaptics.selection()
            scanHits = []
            activePreset = nil
        }
    }

    // MARK: - Pinned Watchlist Chips

    private var favoritesQuickStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(env.favoriteSymbols, id: \.self) { sym in
                    let tick = tape.first { $0.symbol.uppercased() == sym.uppercased() }
                    Button {
                        env.inspectSymbol(sym)
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "star.fill")
                                .font(.system(size: 9))
                                .foregroundStyle(IOSTheme.accent)
                            Text(sym)
                                .font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            if let pct = tick?.changePct {
                                Text(IOSTheme.formatPct(pct))
                                    .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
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

    // MARK: - Direct Custom Symbol Jump

    private var directSearchJumpCard: some View {
        let cleaned = searchText.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        return Button {
            env.inspectSymbol(cleaned)
        } label: {
            HStack {
                Image(systemName: "chart.xyaxis.line")
                    .foregroundStyle(IOSTheme.accent)
                VStack(alignment: .leading, spacing: 2) {
                    Text("直达 \(cleaned) 交互 K 线 & AI 研判")
                        .font(.system(size: 14, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                    Text("支持 Crypto / 美股 / 港股 / A 股实时行情与下单")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                Image(systemName: "chevron.right").foregroundStyle(IOSTheme.accent)
            }
            .iosCard(accentBorder: IOSTheme.accent.opacity(0.45), padding: 13)
        }
        .buttonStyle(.plain)
    }

    // MARK: - Market Breadth Bar

    private func breadthCard(_ b: IOSScannerBreadth) -> some View {
        let up = b.advancers ?? 0
        let down = b.decliners ?? 0
        let total = max(up + down, 1)
        let ratio = Double(up) / Double(total)

        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                IOSSectionLabel(text: "Market Breadth")
                Spacer()
                Text("涨 \(up) · 跌 \(down)")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .monospacedDigit()
            }
            GeometryReader { geo in
                HStack(spacing: 2) {
                    Capsule()
                        .fill(env.gainColor(for: 1))
                        .frame(width: max(8, geo.size.width * ratio))
                    Capsule()
                        .fill(env.gainColor(for: -1))
                }
            }
            .frame(height: 6)
        }
        .iosCard(padding: 13)
    }

    // MARK: - One-Tap Whole-Market Scanner

    private var wholeMarketScanCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Whole-Market Scanner")
                Spacer()
                if scanning { ProgressView().scaleEffect(0.8).tint(IOSTheme.accent) }
            }

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(scanPresets, id: \.id) { preset in
                        let selected = activePreset == preset.id
                        Button {
                            Task { await runScan(presetId: preset.id) }
                        } label: {
                            Label(preset.label, systemImage: preset.icon)
                                .font(.system(size: 12, weight: .bold))
                                .padding(.horizontal, 11)
                                .padding(.vertical, 8)
                                .background(selected ? IOSTheme.accent : IOSTheme.surface)
                                .foregroundStyle(selected ? IOSTheme.onAccent : IOSTheme.text)
                                .clipShape(Capsule())
                        }
                        .disabled(scanning)
                    }
                }
            }

            if !scanHits.isEmpty {
                VStack(spacing: 7) {
                    ForEach(scanHits.prefix(8)) { hit in
                        Button {
                            env.inspectSymbol(hit.symbol)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(hit.symbol)
                                        .font(.system(size: 14, weight: .bold, design: .monospaced))
                                        .foregroundStyle(IOSTheme.text)
                                    if let reason = hit.reason ?? hit.summary, !reason.isEmpty {
                                        Text(reason)
                                            .font(IOSTheme.captionText)
                                            .foregroundStyle(IOSTheme.textSecondary)
                                            .lineLimit(1)
                                    }
                                }
                                Spacer()
                                if let pct = hit.changePct24h {
                                    Text(IOSTheme.formatPct(pct))
                                        .font(IOSTheme.mono)
                                        .foregroundStyle(env.gainColor(for: pct))
                                        .monospacedDigit()
                                }
                                if let score = hit.score {
                                    ObsidianPill(text: String(format: "%.0f分", score), color: IOSTheme.accent)
                                }
                            }
                            .padding(10)
                            .background(IOSTheme.surface)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .iosCard(padding: 14)
    }

    // MARK: - Manipulation Anomaly Radar Strip

    private func radarAnomalyStrip(_ cases: [IOSRadarCaseSummary]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Manipulation Anomaly Radar")
                Spacer()
                ObsidianPill(text: "\(cases.count) 异动", color: IOSTheme.warning)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    ForEach(cases.prefix(10)) { item in
                        Button {
                            env.inspectSymbol(item.symbol)
                        } label: {
                            VStack(alignment: .leading, spacing: 5) {
                                HStack {
                                    Text(item.symbol)
                                        .font(.system(size: 14, weight: .bold, design: .monospaced))
                                        .foregroundStyle(IOSTheme.text)
                                    Spacer()
                                    Text("\(Int((item.confidence * 100).rounded()))%")
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.warning)
                                }
                                Text("\(item.manipulationType) · \(item.lifecycleStage.uppercased())")
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textSecondary)
                                    .lineLimit(1)
                            }
                            .frame(width: 175, alignment: .leading)
                            .padding(11)
                            .background(IOSTheme.surface)
                            .overlay(
                                RoundedRectangle(cornerRadius: 10)
                                    .stroke(IOSTheme.warning.opacity(0.35), lineWidth: 1)
                            )
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .iosCard(padding: 14)
    }

    // MARK: - Ranked Liquid Pairs List

    private var marketListCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "Liquid Universe")
                Spacer()
                if isLoading {
                    ProgressView().scaleEffect(0.8).tint(IOSTheme.accent)
                } else {
                    Text("\(filteredItems.count) 标的 · 点入 K 线")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }

            if filteredItems.isEmpty && !isLoading {
                Text("当前市场暂无快照，可直接在上方搜索框输入标的（如 BTC/USDT 或 NVDA）查看实时 K 线。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            } else {
                ForEach(filteredItems.prefix(30)) { item in
                    Button {
                        env.inspectSymbol(item.symbol)
                    } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 6) {
                                    Text(item.symbol)
                                        .font(.system(size: 14.5, weight: .bold, design: .monospaced))
                                        .foregroundStyle(IOSTheme.text)
                                    if let sec = item.sector, !sec.isEmpty {
                                        Text(sec)
                                            .font(.system(size: 10))
                                            .foregroundStyle(IOSTheme.textMuted)
                                            .lineLimit(1)
                                    }
                                }
                                if let name = item.name, !name.isEmpty {
                                    Text(name)
                                        .font(IOSTheme.captionText)
                                        .foregroundStyle(IOSTheme.textSecondary)
                                        .lineLimit(1)
                                }
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                Text(item.effectivePrice > 0 ? IOSTheme.formatPrice(item.effectivePrice) : "—")
                                    .font(IOSTheme.monoMetric)
                                    .foregroundStyle(IOSTheme.text)
                                    .monospacedDigit()
                                Text(IOSTheme.formatPct(item.effectiveChangePct))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(env.gainColor(for: item.effectiveChangePct))
                                    .monospacedDigit()
                            }
                        }
                        .padding(.vertical, 9)
                        .padding(.horizontal, 11)
                        .background(IOSTheme.surface)
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .iosCard(padding: 14)
    }

    // MARK: - Data Loading

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let snapTask = try? api.getScannerSnapshot(marketId: marketScope, limit: 40)
        async let radarTask = try? api.getManipulationRadar()
        async let tapeTask = try? api.getMarketTape()

        if let s = await snapTask { snapshot = s }
        if let r = await radarTask { radar = r }
        if let t = await tapeTask { tape = t }
        isLoading = false
    }

    private func runScan(presetId: String) async {
        scanning = true
        activePreset = presetId
        errorMsg = nil
        IOSHaptics.mediumTap()
        do {
            scanHits = try await api.runMarketScan(presetId: presetId, marketId: marketScope)
            IOSHaptics.orderSuccess()
        } catch {
            errorMsg = "扫描失败：\(error.localizedDescription)"
        }
        scanning = false
    }
}

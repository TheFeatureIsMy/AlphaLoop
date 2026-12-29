import Charts
import SwiftUI

/// Native Interactive Symbol Combat Terminal:
/// Swift Charts Candlestick/Area + Volume + Touch Scrubbing + Haptic Ticks +
/// SL/TP Overlay Lines + 1-Tap AI V5 Research + Quick Order + Price Alert.
struct IOSSymbolDetailView: View {
    @Bindable var env: IOSAppEnvironment
    let inspection: IOSSymbolInspection

    @Environment(\.dismiss) private var dismiss

    @State private var timeframe = "15m"
    @State private var chartStyle = 0 // 0 = Candlestick, 1 = Area
    @State private var candles: [IOSCandleBar] = []
    @State private var selectedTime: Int?
    @State private var isLoading = false
    @State private var errorMsg: String?
    @State private var statusBanner: String?
    @State private var launchingAI = false
    @State private var showAlertSheet = false

    private let timeframes = ["5m", "15m", "1h", "4h", "1d"]
    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    private var latestCandle: IOSCandleBar? { candles.last }
    private var selectedCandle: IOSCandleBar? {
        guard let t = selectedTime else { return nil }
        return candles.min(by: { abs($0.time - t) < abs($1.time - t) })
    }
    private var hudCandle: IOSCandleBar? { selectedCandle ?? latestCandle }

    private var isFavorite: Bool {
        env.favoriteSymbols.contains(inspection.symbol.uppercased())
    }

    private var inferredMarket: String {
        let s = inspection.symbol.uppercased()
        if s.contains("/") || s.hasSuffix("USDT") || s.hasSuffix("USD") { return "crypto" }
        if s.hasSuffix(".HK") { return "hk_stock" }
        if s.hasSuffix(".SH") || s.hasSuffix(".SZ") { return "a_share" }
        return "us_stock"
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        priceHeader
                        timeframeAndStyleRow
                        chartCard
                        tacticalActionBar

                        if let statusBanner {
                            Text(statusBanner)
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
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 40)
                }
                .refreshable { await loadCandles() }
            }
            .navigationTitle(inspection.symbol)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        env.toggleFavorite(inspection.symbol)
                    } label: {
                        Image(systemName: isFavorite ? "star.fill" : "star")
                            .foregroundStyle(isFavorite ? IOSTheme.accent : IOSTheme.textSecondary)
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("关闭") { dismiss() }
                }
            }
            .task(id: "\(inspection.symbol)-\(timeframe)") {
                await loadCandles()
            }
            .sheet(isPresented: $showAlertSheet) {
                IOSQuickSymbolAlertSheet(
                    client: env.client,
                    symbol: inspection.symbol,
                    referencePrice: latestCandle?.close ?? 0
                ) { msg in
                    statusBanner = msg
                    IOSHaptics.orderSuccess()
                }
                .presentationDetents([.medium])
                .presentationDragIndicator(.visible)
            }
        }
    }

    // MARK: - Live Price & OHLCV Scrubbing HUD

    private var priceHeader: some View {
        let current = hudCandle?.close ?? inspection.entryPrice ?? 0
        let firstOpen = candles.first?.open ?? current
        let barOpen = hudCandle?.open ?? firstOpen
        let changePct: Double = {
            if selectedCandle != nil {
                return barOpen > 0 ? ((current - barOpen) / barOpen) * 100 : 0
            }
            return firstOpen > 0 ? ((current - firstOpen) / firstOpen) * 100 : 0
        }()
        let color = env.gainColor(for: changePct)

        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(current > 0 ? IOSTheme.formatPrice(current) : "—")
                    .font(.system(size: 32, weight: .bold, design: .rounded))
                    .foregroundStyle(IOSTheme.platinum)
                    .monospacedDigit()
                ObsidianPill(text: IOSTheme.formatPct(changePct), color: color)
                Spacer()
                ObsidianPill(text: inferredMarket.uppercased(), color: IOSTheme.info)
            }

            if let c = hudCandle {
                HStack(spacing: 12) {
                    ohlcItem("开", IOSTheme.formatPrice(c.open))
                    ohlcItem("高", IOSTheme.formatPrice(c.high))
                    ohlcItem("低", IOSTheme.formatPrice(c.low))
                    ohlcItem("收", IOSTheme.formatPrice(c.close))
                    Spacer()
                    Text(formatTime(c.date))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
        }
        .iosCard(padding: 14)
    }

    private func ohlcItem(_ label: String, _ val: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label).font(.system(size: 9, weight: .semibold)).foregroundStyle(IOSTheme.textMuted)
            Text(val).font(.system(size: 11, weight: .semibold, design: .monospaced)).foregroundStyle(IOSTheme.text).monospacedDigit()
        }
    }

    private var timeframeAndStyleRow: some View {
        HStack(spacing: 8) {
            HStack(spacing: 4) {
                ForEach(timeframes, id: \.self) { tf in
                    let active = tf == timeframe
                    Button(tf) {
                        IOSHaptics.selection()
                        timeframe = tf
                    }
                    .font(.system(size: 12, weight: .bold, design: .monospaced))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(active ? IOSTheme.accent.opacity(0.2) : IOSTheme.surface)
                    .foregroundStyle(active ? IOSTheme.accent : IOSTheme.textSecondary)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }
            Spacer()
            Picker("图型", selection: $chartStyle) {
                Image(systemName: "chart.bar.xaxis").tag(0)
                Image(systemName: "chart.xyaxis.line").tag(1)
            }
            .pickerStyle(.segmented)
            .frame(width: 84)
        }
    }

    // MARK: - Interactive Native Swift Charts (Candlestick + Volume)

    private var chartCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            if isLoading && candles.isEmpty {
                ProgressView("加载 K 线数据…")
                    .tint(IOSTheme.accent)
                    .frame(maxWidth: .infinity, minHeight: 240)
            } else if candles.isEmpty {
                Text("暂未拉取到 \(inspection.symbol) 的 \(timeframe) 行情数据，请切换周期或稍后下拉刷新。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .frame(maxWidth: .infinity, minHeight: 160)
            } else {
                let slice = Array(candles.suffix(70))
                let rawMin = slice.map(\.low).min() ?? 0
                let rawMax = slice.map(\.high).max() ?? 1
                let pad = max((rawMax - rawMin) * 0.08, rawMax * 0.002)
                let minY = max(0, rawMin - pad)
                let maxY = rawMax + pad

                Chart {
                    ForEach(slice) { bar in
                        let isUp = bar.close >= bar.open
                        let barColor = env.gainColor(for: isUp ? 1 : -1)

                        if chartStyle == 0 {
                            // Wick (Low to High)
                            RuleMark(
                                x: .value("Time", bar.time),
                                yStart: .value("Low", bar.low),
                                yEnd: .value("High", bar.high)
                            )
                            .lineStyle(StrokeStyle(lineWidth: 1.2))
                            .foregroundStyle(barColor.opacity(0.85))

                            // Body (Open to Close)
                            BarMark(
                                x: .value("Time", bar.time),
                                yStart: .value("Open", min(bar.open, bar.close)),
                                yEnd: .value("Close", max(bar.open, bar.close)),
                                width: .fixed(4)
                            )
                            .foregroundStyle(barColor)
                        } else {
                            AreaMark(
                                x: .value("Time", bar.time),
                                yStart: .value("Base", minY),
                                yEnd: .value("Close", bar.close)
                            )
                            .foregroundStyle(
                                LinearGradient(
                                    colors: [IOSTheme.accent.opacity(0.28), IOSTheme.accent.opacity(0.01)],
                                    startPoint: .top,
                                    endPoint: .bottom
                                )
                            )
                            LineMark(
                                x: .value("Time", bar.time),
                                y: .value("Close", bar.close)
                            )
                            .lineStyle(StrokeStyle(lineWidth: 2))
                            .foregroundStyle(IOSTheme.accent)
                        }
                    }

                    // Position overlay lines (Entry / SL / TP)
                    if let entry = inspection.entryPrice, entry >= minY && entry <= maxY {
                        RuleMark(y: .value("Entry", entry))
                            .foregroundStyle(IOSTheme.accent.opacity(0.8))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    }
                    if let sl = inspection.stopLoss, sl >= minY && sl <= maxY {
                        RuleMark(y: .value("SL", sl))
                            .foregroundStyle(IOSTheme.bear.opacity(0.85))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    }
                    if let tp = inspection.takeProfit, tp >= minY && tp <= maxY {
                        RuleMark(y: .value("TP", tp))
                            .foregroundStyle(IOSTheme.bull.opacity(0.85))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    }

                    if let sel = selectedCandle {
                        RuleMark(x: .value("Crosshair", sel.time))
                            .foregroundStyle(IOSTheme.platinum.opacity(0.45))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                    }
                }
                .chartYScale(domain: minY...maxY)
                .chartXAxis(.hidden)
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 4)) { value in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                            .foregroundStyle(IOSTheme.border)
                        AxisValueLabel {
                            if let p = value.as(Double.self) {
                                Text(IOSTheme.formatPrice(p))
                                    .font(.system(size: 9, design: .monospaced))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                }
                .chartXSelection(value: $selectedTime)
                .onChange(of: selectedTime) { _, newVal in
                    if newVal != nil { IOSHaptics.selection() }
                }
                .frame(height: 230)

                // Synchronized Volume Sub-Chart
                Chart(slice) { bar in
                    let isUp = bar.close >= bar.open
                    BarMark(
                        x: .value("Time", bar.time),
                        y: .value("Vol", bar.volume),
                        width: .fixed(3.5)
                    )
                    .foregroundStyle(env.gainColor(for: isUp ? 1 : -1).opacity(0.45))
                }
                .chartXAxis(.hidden)
                .chartYAxis(.hidden)
                .frame(height: 44)

                Text("手指在图表上按住左右滑动，可带触感反馈查看每根 K 线 OHLCV。")
                    .font(.system(size: 10.5))
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
        .iosCard(padding: 14)
    }

    // MARK: - Tactical Action Dock

    private var tacticalActionBar: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                Button {
                    dismiss()
                    env.openQuickFollow(
                        symbol: inspection.symbol,
                        side: "buy",
                        thesis: "基于 \(inspection.symbol) \(timeframe) K 线结构发起的顺势做多跟单。",
                        referencePrice: latestCandle?.close ?? inspection.entryPrice,
                        stopLoss: inspection.stopLoss,
                        takeProfit: inspection.takeProfit
                    )
                } label: {
                    Label("风控跟单 · 做多", systemImage: "arrow.up.right")
                        .font(.system(size: 14, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 13)
                        .background(env.gainColor(for: 1))
                        .foregroundStyle(IOSTheme.onAccent)
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                }

                Button {
                    dismiss()
                    env.openQuickFollow(
                        symbol: inspection.symbol,
                        side: "sell",
                        thesis: "基于 \(inspection.symbol) \(timeframe) K 线结构发起的反向做空跟单。",
                        referencePrice: latestCandle?.close ?? inspection.entryPrice,
                        stopLoss: inspection.stopLoss,
                        takeProfit: inspection.takeProfit
                    )
                } label: {
                    Label("风控跟单 · 做空", systemImage: "arrow.down.right")
                        .font(.system(size: 14, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 13)
                        .background(env.gainColor(for: -1).opacity(0.2))
                        .foregroundStyle(env.gainColor(for: -1))
                        .overlay(
                            RoundedRectangle(cornerRadius: 12)
                                .stroke(env.gainColor(for: -1).opacity(0.45), lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                }
            }

            HStack(spacing: 10) {
                Button {
                    Task { await triggerAIResearch() }
                } label: {
                    HStack(spacing: 6) {
                        if launchingAI { ProgressView().tint(IOSTheme.accent) }
                        Label(launchingAI ? "已发起研判…" : "AI V5 深度研判", systemImage: "sparkles")
                            .font(.system(size: 13, weight: .bold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 11)
                    .background(IOSTheme.accent.opacity(0.16))
                    .foregroundStyle(IOSTheme.accent)
                    .clipShape(RoundedRectangle(cornerRadius: 11))
                }
                .disabled(launchingAI)

                Button {
                    IOSHaptics.lightTap()
                    showAlertSheet = true
                } label: {
                    Label("价格告警", systemImage: "bell.badge.fill")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 11)
                        .background(IOSTheme.surfaceElevated)
                        .foregroundStyle(IOSTheme.text)
                        .clipShape(RoundedRectangle(cornerRadius: 11))
                }
            }
        }
    }

    // MARK: - Actions

    private func loadCandles() async {
        isLoading = true
        errorMsg = nil
        do {
            candles = try await api.getCandles(symbol: inspection.symbol, timeframe: timeframe, limit: 120)
        } catch {
            errorMsg = "行情拉取失败：\(error.localizedDescription)"
        }
        isLoading = false
    }

    private func triggerAIResearch() async {
        launchingAI = true
        errorMsg = nil
        IOSHaptics.mediumTap()
        do {
            let run = try await api.launchAIResearch(
                symbol: inspection.symbol,
                market: inferredMarket,
                horizon: "medium"
            )
            statusBanner = "已启动 \(inspection.symbol) V5 多智体深度研判（#\(run.id)），完成后可在「情报 → AI 研报」查看结论。"
            IOSHaptics.orderSuccess()
        } catch {
            errorMsg = error.localizedDescription
        }
        launchingAI = false
    }

    private func formatTime(_ date: Date) -> String {
        let df = DateFormatter()
        df.dateFormat = timeframe == "1d" ? "MM-dd" : "MM-dd HH:mm"
        return df.string(from: date)
    }
}

private struct IOSQuickSymbolAlertSheet: View {
    let client: LiveNetworkClient
    let symbol: String
    let referencePrice: Double
    let onCreated: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var conditionType = "price_above"
    @State private var thresholdText = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("为 \(symbol) 创建价格告警") {
                    Picker("触发条件", selection: $conditionType) {
                        Text("价格上穿").tag("price_above")
                        Text("价格下穿").tag("price_below")
                        Text("RSI 超卖 (<)").tag("rsi_below")
                        Text("RSI 超买 (>)").tag("rsi_above")
                    }
                    TextField("阈值", text: $thresholdText)
                        .keyboardType(.decimalPad)
                }
                if let error {
                    Section { Text(error).foregroundStyle(IOSTheme.bear).font(IOSTheme.mono) }
                }
            }
            .navigationTitle("新建告警")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("保存") { Task { await save() } }
                        .disabled(busy || Double(thresholdText) == nil)
                }
            }
            .onAppear {
                if referencePrice > 0 {
                    thresholdText = IOSTheme.formatPrice(referencePrice * 1.03)
                }
            }
        }
    }

    private func save() async {
        guard let val = Double(thresholdText) else { return }
        busy = true
        do {
            _ = try await IOSMobileAPI(client: client).createAlert(
                symbol: symbol,
                conditionType: conditionType,
                threshold: val,
                note: "来自 K 线详情快捷创建"
            )
            onCreated("已为 \(symbol) 创建告警（阈值 \(IOSTheme.formatPrice(val))）")
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }
}

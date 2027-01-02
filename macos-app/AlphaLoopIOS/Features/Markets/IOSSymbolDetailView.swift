import CandleKit
import SwiftUI

struct IOSSymbolDetailView: View {
    @Environment(\.colorScheme) private var colorScheme
    @Bindable var env: IOSAppEnvironment
    @State private var vm: SymbolDetailViewModel
    @State private var debouncer = IOSDebouncer()
    @State private var chartState = CandleChartState(candleSpacing: 9)
    @State private var inspectedCandle: Candle?
    @State private var seriesType: ChartSeriesType = .candles
    @State private var enabledIndicators: Set<IndicatorChoice> = [.ma7, .ema25]
    @State private var selectedEventTitle: String?
    @Namespace private var tfNamespace

    private let timeframes = ["15m", "1h", "4h", "1d"]

    private enum IndicatorChoice: String, CaseIterable, Identifiable {
        case ma7 = "MA7"
        case ema25 = "EMA25"
        case boll = "BOLL"
        case vwap = "VWAP"

        var id: String { rawValue }

        var swatch: Color {
            switch self {
            case .ma7: return Color(red: 0.96, green: 0.65, blue: 0.14)
            case .ema25: return Color(red: 0.44, green: 0.56, blue: 1.0)
            case .boll: return IOSTheme.info
            case .vwap: return IOSTheme.textSecondary
            }
        }
    }

    init(env: IOSAppEnvironment, inspection: IOSSymbolInspection) {
        self.env = env
        _vm = State(initialValue: SymbolDetailViewModel(env: env, inspection: inspection))
    }

    private var sl: Double? { vm.inspection.stopLoss ?? vm.latestSignal?.stopLoss }
    private var tp: Double? { vm.inspection.takeProfit ?? vm.latestSignal?.takeProfit }
    private var entry: Double? { vm.inspection.entryPrice ?? vm.latestSignal?.entryPrice }

    private var isFavorite: Bool {
        env.favoriteSymbols.contains(vm.symbol)
    }

    /// Sorted ascending and deduplicated by timestamp as required by CandleKit.
    private var chartCandles: [Candle] {
        var seen = Set<Date>()
        var result: [Candle] = []
        result.reserveCapacity(vm.candles.count)
        for bar in vm.candles.sorted(by: { $0.time < $1.time }) {
            let date = bar.date
            guard seen.insert(date).inserted else { continue }
            result.append(Candle(
                time: date,
                open: bar.open,
                high: bar.high,
                low: bar.low,
                close: bar.close,
                volume: bar.volume
            ))
        }
        return result
    }

    private var activeIndicators: [ChartIndicator] {
        var items: [ChartIndicator] = []
        if enabledIndicators.contains(.ma7) {
            items.append(.sma(7, color: Color(red: 0.96, green: 0.65, blue: 0.14), lineWidth: 1.25))
        }
        if enabledIndicators.contains(.ema25) {
            items.append(.ema(25, color: Color(red: 0.44, green: 0.56, blue: 1.0), lineWidth: 1.25))
        }
        if enabledIndicators.contains(.boll) {
            items.append(.bollingerBands(period: 20, multiplier: 2))
        }
        if enabledIndicators.contains(.vwap) {
            items.append(.vwap())
        }
        return items
    }

    private var chartOrderLines: [ChartOrderLine] {
        var lines: [ChartOrderLine] = []
        if let entry, entry > 0 {
            lines.append(ChartOrderLine(
                id: "entry",
                price: entry,
                kind: .position,
                label: L10n.zh("入场", en: "Entry")
            ))
        }
        if let sl, sl > 0 {
            lines.append(ChartOrderLine(
                id: "sl",
                price: sl,
                kind: .stopLoss,
                label: L10n.zh("止损", en: "SL")
            ))
        }
        if let tp, tp > 0 {
            lines.append(ChartOrderLine(
                id: "tp",
                price: tp,
                kind: .takeProfit,
                label: L10n.zh("止盈", en: "TP")
            ))
        }
        return lines
    }

    private var chartEvents: [ChartEvent] {
        guard !chartCandles.isEmpty else { return [] }
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let isoBasic = ISO8601DateFormatter()
        let firstTime = chartCandles.first!.time
        let lastTime = chartCandles.last!.time

        return vm.signals.prefix(6).compactMap { signal in
            guard let raw = signal.createdAt else { return nil }
            guard let dt = iso.date(from: raw) ?? isoBasic.date(from: raw) else { return nil }
            guard dt >= firstTime && dt <= lastTime else { return nil }
            let dir = signal.isShort ? L10n.IOS.short : L10n.IOS.long
            return ChartEvent(
                time: dt,
                kind: .custom,
                title: "\(dir) · \(signal.confidencePct)%",
                detail: signal.displayThesis
            )
        }
    }

    private var candleStyle: CandleChartStyle {
        CandleChartStyle(
            upColor: env.gainUpColor,
            downColor: env.gainDownColor,
            bodyWidthRatio: 0.68,
            volumeOpacity: 0.28,
            gridColor: IOSTheme.hairline,
            axisLabelColor: IOSTheme.textMuted,
            crosshairColor: IOSTheme.textSecondary,
            indicatorPalette: [
                Color(red: 0.96, green: 0.65, blue: 0.14),
                Color(red: 0.44, green: 0.56, blue: 1.0),
                IOSTheme.info,
                IOSTheme.textSecondary,
            ],
            priceAxisMaterial: .ultraThinMaterial,
            crosshairDimOpacity: 0.30,
            seriesType: seriesType
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners
                    .padding(.horizontal, IOSSpacing.md)

                heroPriceHeader
                    .padding(.horizontal, IOSSpacing.md)

                ohlcReadoutBar
                    .padding(.horizontal, IOSSpacing.md)

                timeframeBar
                    .padding(.horizontal, IOSSpacing.md)

                // Edge-to-edge native CandleKit canvas (zero card-in-card chrome)
                chartSection

                indicatorToolbar
                    .padding(.horizontal, IOSSpacing.md)

                if let selectedEventTitle {
                    HStack(spacing: 8) {
                        Image(systemName: "sparkles")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(IOSTheme.info)
                        Text(selectedEventTitle)
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(IOSTheme.text)
                            .lineLimit(2)
                        Spacer()
                        Button {
                            withAnimation(.snappy(duration: 0.22)) {
                                self.selectedEventTitle = nil
                            }
                        } label: {
                            Image(systemName: "xmark")
                                .font(.system(size: 10, weight: .bold))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        .buttonStyle(.plain)
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    .padding(.horizontal, IOSSpacing.md)
                    .transition(.opacity.combined(with: .move(edge: .top)))
                }

                if entry != nil || sl != nil || tp != nil {
                    protectionSummaryBand
                        .padding(.horizontal, IOSSpacing.md)
                }

                if !vm.signals.isEmpty {
                    relatedSignalsSection
                        .padding(.horizontal, IOSSpacing.md)
                }
            }
            .padding(.top, IOSSpacing.xs)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .toolbar(.hidden, for: .tabBar)
        .safeAreaInset(edge: .bottom) {
            stickyActionDock
        }
        .navigationTitle(vm.symbol)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker(L10n.zh("图表样式", en: "Chart Style"), selection: $seriesType) {
                        Label(L10n.zh("蜡烛图", en: "Candles"), systemImage: "chart.bar.xaxis").tag(ChartSeriesType.candles)
                        Label(L10n.zh("面积图", en: "Area"), systemImage: "chart.line.uptrend.xyaxis").tag(ChartSeriesType.area)
                        Label(L10n.zh("折线图", en: "Line"), systemImage: "waveform.path.ecg").tag(ChartSeriesType.line)
                        Label("Heikin-Ashi", systemImage: "chart.bar.fill").tag(ChartSeriesType.heikinAshi)
                    }
                    if !chartState.isFollowingLatest {
                        Button {
                            chartState.scrollToLatest()
                            IOSHaptics.selection()
                        } label: {
                            Label(L10n.zh("回到最新 K 线", en: "Jump to Latest"), systemImage: "arrow.right.to.line")
                        }
                    }
                    Button {
                        chartState.resetZoom()
                        chartState.resetPriceScale()
                        IOSHaptics.selection()
                    } label: {
                        Label(L10n.zh("重置缩放", en: "Reset Zoom"), systemImage: "arrow.counterclockwise")
                    }
                } label: {
                    Image(systemName: "slider.horizontal.3")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                }
                .accessibilityLabel(L10n.zh("图表选项", en: "Chart Options"))
            }

            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    env.toggleFavorite(vm.symbol)
                    IOSHaptics.selection()
                } label: {
                    Image(systemName: isFavorite ? "star.fill" : "star")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(isFavorite ? IOSTheme.warning : IOSTheme.textSecondary)
                        .symbolEffect(.bounce, value: isFavorite)
                }
                .accessibilityLabel(L10n.zh("自选收藏", en: "Toggle Favorite"))
            }
        }
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.realtimeSocket.signalRevision) {
            debouncer.schedule(after: 900) {
                await vm.refresh(force: false)
            }
        }
    }

    // MARK: - Borderless Price Hero (Real Crypto SVG + Numeric Roll)

    private var heroPriceHeader: some View {
        let displayedPrice = inspectedCandle?.close ?? vm.lastPrice
        let changeColor = env.gainColor(for: vm.changePct)

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                IOSAssetGlyph(symbol: vm.symbol, size: 38)
                VStack(alignment: .leading, spacing: 2) {
                    Text(vm.symbol)
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                    Text("\(L10n.IOS.market) · \(IOSMarketInference.market(for: vm.symbol).uppercased()) · \(vm.timeframe.uppercased())")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                if !chartState.isFollowingLatest {
                    Button {
                        chartState.scrollToLatest()
                        IOSHaptics.selection()
                    } label: {
                        Image(systemName: "arrow.right.to.line")
                            .font(.system(size: 12, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                            .frame(width: 30, height: 30)
                            .background(IOSTheme.surface, in: Circle())
                    }
                    .buttonStyle(.iosCardPress)
                    .transition(.scale.combined(with: .opacity))
                }
            }

            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(displayedPrice > 0 ? IOSTheme.formatPrice(displayedPrice) : "—")
                    .font(.system(size: 36, weight: .bold, design: .rounded))
                    .tracking(-0.8)
                    .monospacedDigit()
                    .contentTransition(.numericText(value: displayedPrice))
                    .animation(.snappy(duration: 0.25), value: displayedPrice)
                    .foregroundStyle(IOSTheme.text)
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)

                Text(String(format: "%+.2f%%", vm.changePct))
                    .font(.system(size: 13, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(changeColor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3.5)
                    .background(changeColor.opacity(0.13), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            }
        }
    }

    // MARK: - Live Crosshair OHLC Strip

    private var ohlcReadoutBar: some View {
        let bar = inspectedCandle ?? chartCandles.last
        let oText = bar.map { IOSTheme.formatPrice($0.open) } ?? "—"
        let hText = bar.map { IOSTheme.formatPrice($0.high) } ?? "—"
        let lText = bar.map { IOSTheme.formatPrice($0.low) } ?? "—"
        let cText = bar.map { IOSTheme.formatPrice($0.close) } ?? "—"

        return HStack(spacing: 0) {
            ohlcCell(L10n.zh("开", en: "O"), value: oText, tint: IOSTheme.text)
            ohlcCell(L10n.zh("高", en: "H"), value: hText, tint: env.gainUpColor)
            ohlcCell(L10n.zh("低", en: "L"), value: lText, tint: env.gainDownColor)
            ohlcCell(L10n.zh("收", en: "C"), value: cText, tint: IOSTheme.text, alignment: .trailing)
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 10)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }

    private func ohlcCell(
        _ label: String,
        value: String,
        tint: Color,
        alignment: HorizontalAlignment = .leading
    ) -> some View {
        VStack(alignment: alignment, spacing: 1) {
            Text(label)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(.system(size: 11.5, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(tint)
                .lineLimit(1)
                .minimumScaleFactor(0.72)
        }
        .frame(maxWidth: .infinity, alignment: alignment == .trailing ? .trailing : .leading)
    }

    // MARK: - Adaptive Timeframe Selector (Matched Spring Capsule)

    private var timeframeBar: some View {
        HStack(spacing: 2) {
            ForEach(timeframes, id: \.self) { tf in
                let active = vm.timeframe == tf
                Button {
                    guard !active else { return }
                    IOSHaptics.selection()
                    withAnimation(.spring(response: 0.30, dampingFraction: 0.82)) {
                        Task { await vm.changeTimeframe(tf) }
                    }
                } label: {
                    Text(tf.uppercased())
                        .font(.system(size: 12, weight: active ? .bold : .medium))
                        .monospacedDigit()
                        .foregroundStyle(active ? IOSTheme.text : IOSTheme.textSecondary)
                        .frame(maxWidth: .infinity, minHeight: 30)
                        .background {
                            if active {
                                RoundedRectangle(cornerRadius: 7, style: .continuous)
                                    .fill(IOSTheme.surfaceElevated)
                                    .shadow(color: Color.black.opacity(0.08), radius: 2, x: 0, y: 1)
                                    .matchedGeometryEffect(id: "tfActiveThumb", in: tfNamespace)
                            }
                        }
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("tf-\(tf)")
            }
        }
        .padding(3)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    // MARK: - Full-Bleed Native CandleKit Chart

    @ViewBuilder
    private var chartSection: some View {
        if vm.isInitialLoading {
            IOSSkeletonRows(count: 3)
                .padding(.horizontal, IOSSpacing.md)
                .frame(height: 312)
        } else if vm.shouldShowCandlesEmptyState {
            IOSEmptyStateView(
                title: L10n.IOS.klineTitle,
                message: L10n.zh("当前周期暂无 K 线数据，可切换其他周期重试。", en: "No candles in this timeframe; try another interval."),
                systemImage: "chart.xyaxis.line"
            )
            .padding(.horizontal, IOSSpacing.md)
            .frame(height: 312)
        } else if !chartCandles.isEmpty {
            CandlestickChart(chartCandles, state: chartState)
                .candleChartStyle(candleStyle)
                .marketDataStyle(MarketDataStyle(bidColor: env.gainUpColor, askColor: env.gainDownColor))
                .seriesType(seriesType)
                .indicators(activeIndicators)
                .orderLines(chartOrderLines)
                .eventMarkers(chartEvents) { cluster in
                    IOSHaptics.selection()
                    withAnimation(.snappy(duration: 0.22)) {
                        let primary = cluster.primary
                        selectedEventTitle = primary.detail.map { "\(primary.title) · \($0)" } ?? primary.title
                    }
                }
                .volumeVisible(true)
                .headerVisible(false)
                .onCrosshairChange { candle in
                    inspectedCandle = candle
                }
                .frame(height: 320)
                .accessibilityIdentifier("candlekit-chart")
        }
    }

    // MARK: - Indicator Overlay Chips

    private var indicatorToolbar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(IndicatorChoice.allCases) { choice in
                    let active = enabledIndicators.contains(choice)
                    Button {
                        IOSHaptics.selection()
                        withAnimation(.snappy(duration: 0.2)) {
                            if active {
                                enabledIndicators.remove(choice)
                            } else {
                                enabledIndicators.insert(choice)
                            }
                        }
                    } label: {
                        HStack(spacing: 5) {
                            Circle()
                                .fill(active ? choice.swatch : IOSTheme.textMuted.opacity(0.45))
                                .frame(width: 6, height: 6)
                            Text(choice.rawValue)
                                .font(.system(size: 11.5, weight: active ? .semibold : .medium))
                                .monospacedDigit()
                                .foregroundStyle(active ? IOSTheme.text : IOSTheme.textSecondary)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(active ? IOSTheme.surfaceElevated : IOSTheme.surface, in: Capsule())
                        .overlay(
                            Capsule()
                                .stroke(active ? choice.swatch.opacity(0.45) : Color.clear, lineWidth: 0.75)
                        )
                    }
                    .buttonStyle(.plain)
                }

                Spacer(minLength: 4)

                Text(L10n.zh("长按十字光标 · 双指缩放", en: "Hold crosshair · Pinch zoom"))
                    .font(.system(size: 10.5))
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
    }

    // MARK: - Protection Summary Strip

    private var protectionSummaryBand: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                protectionCell(L10n.IOS.entryPrice, value: entry, tint: IOSTheme.text, alignment: .leading)
                protectionCell(L10n.IOS.stopLoss, value: sl, tint: IOSTheme.riskDanger, alignment: .center)
                protectionCell(L10n.IOS.takeProfit, value: tp, tint: env.gainUpColor, alignment: .trailing)
            }
            .padding(.vertical, 10)
            .padding(.horizontal, 12)
        }
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
    }

    private func protectionCell(_ title: String, value: Double?, tint: Color, alignment: HorizontalAlignment) -> some View {
        VStack(alignment: alignment, spacing: 2) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value.map { IOSTheme.formatPrice($0) } ?? "—")
                .font(.system(size: 13.5, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(value != nil ? tint : IOSTheme.textMuted)
        }
        .frame(maxWidth: .infinity, alignment: alignment == .center ? .center : (alignment == .trailing ? .trailing : .leading))
    }

    // MARK: - Related Signals

    private var relatedSignalsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            Text("\(L10n.IOS.relatedSignals) (\(vm.signals.count))")
                .font(IOSTheme.sectionTitle)
                .foregroundStyle(IOSTheme.text)
                .padding(.top, 4)

            VStack(spacing: 0) {
                let items = Array(vm.signals.prefix(8))
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, signal in
                    NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSBadge(
                                text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                                color: signal.isShort ? env.gainDownColor : env.gainUpColor
                            )
                            VStack(alignment: .leading, spacing: 2) {
                                Text(signal.displayThesis)
                                    .font(.system(size: 14))
                                    .foregroundStyle(IOSTheme.text)
                                    .lineLimit(2)
                                Text("\(L10n.IOS.confidence) \(signal.confidencePct)%")
                                    .font(.system(size: 11.5, weight: .medium))
                                    .monospacedDigit()
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        .padding(.vertical, 11)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.iosCardPress)

                    if idx < items.count - 1 {
                        IOSHairlineDivider()
                    }
                }
            }
        }
    }

    private var actionButtonForeground: Color {
        colorScheme == .dark ? Color.black : Color.white
    }

    // MARK: - Sticky Trade Action Dock

    private var stickyActionDock: some View {
        HStack(spacing: IOSSpacing.xs) {
            Button {
                IOSHaptics.selection()
                env.present(.alertEditor(symbol: vm.symbol, referencePrice: vm.lastPrice > 0 ? vm.lastPrice : nil))
            } label: {
                Image(systemName: "bell")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                    .frame(width: 48, height: 46)
                    .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
            .buttonStyle(.iosCardPress)
            .accessibilityLabel(L10n.IOS.priceAlert)

            Button {
                IOSHaptics.selection()
                let ref = vm.lastPrice
                let buySL = sl.flatMap { (ref <= 0 || $0 < ref) ? $0 : nil }
                let buyTP = tp.flatMap { (ref <= 0 || $0 > ref) ? $0 : nil }
                env.openQuickFollow(
                    symbol: vm.symbol,
                    side: "buy",
                    referencePrice: ref > 0 ? ref : nil,
                    stopLoss: buySL,
                    takeProfit: buyTP
                )
            } label: {
                Text(L10n.zh("买入做多", en: "Buy / Long"))
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(actionButtonForeground)
                    .frame(maxWidth: .infinity, minHeight: 46)
                    .background(env.gainUpColor, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
            .buttonStyle(.iosCardPress)

            Button {
                IOSHaptics.selection()
                let ref = vm.lastPrice
                let sellSL = sl.flatMap { (ref <= 0 || $0 > ref) ? $0 : nil }
                let sellTP = tp.flatMap { (ref <= 0 || $0 < ref) ? $0 : nil }
                env.openQuickFollow(
                    symbol: vm.symbol,
                    side: "sell",
                    referencePrice: ref > 0 ? ref : nil,
                    stopLoss: sellSL,
                    takeProfit: sellTP
                )
            } label: {
                Text(L10n.zh("卖出做空", en: "Sell / Short"))
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(actionButtonForeground)
                    .frame(maxWidth: .infinity, minHeight: 46)
                    .background(env.gainDownColor, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
            .buttonStyle(.iosCardPress)
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.top, 10)
        .padding(.bottom, 8)
        .background(.ultraThinMaterial)
        .overlay(alignment: .top) {
            IOSHairlineDivider()
        }
    }

    // MARK: - Banners

    @ViewBuilder
    private var banners: some View {
        if let actionError = vm.actionError, !actionError.isEmpty {
            IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let loadError = vm.loadError, vm.candles.isEmpty {
            IOSStatusBanner(
                message: loadError,
                kind: .error,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
        ForEach(vm.sectionErrors.keys.sorted(), id: \.self) { key in
            if let msg = vm.sectionErrors[key], !(key == "candles" && vm.candles.isEmpty && vm.loadError != nil) {
                IOSStatusBanner(
                    message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                    kind: .warning,
                    onRetry: { Task { await vm.refresh(force: true) } }
                )
            }
        }
    }
}

import SwiftUI

struct IOSSymbolDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: SymbolDetailViewModel
    @State private var debouncer = IOSDebouncer()
    @Namespace private var tfNamespace

    private let timeframes = ["15m", "1h", "4h", "1d"]

    init(env: IOSAppEnvironment, inspection: IOSSymbolInspection) {
        self.env = env
        _vm = State(initialValue: SymbolDetailViewModel(env: env, inspection: inspection))
    }

    private var sl: Double? { vm.inspection.stopLoss ?? vm.latestSignal?.stopLoss }
    private var tp: Double? { vm.inspection.takeProfit ?? vm.latestSignal?.takeProfit }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                banners
                heroPriceHeader
                klineCard

                if !vm.signals.isEmpty {
                    relatedSignalsSection
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .safeAreaInset(edge: .bottom) {
            stickyActionDock
        }
        .navigationTitle(vm.symbol)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    env.toggleFavorite(vm.symbol)
                    IOSHaptics.selection()
                } label: {
                    Image(systemName: env.favoriteSymbols.contains(vm.symbol) ? "heart.fill" : "heart")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(env.favoriteSymbols.contains(vm.symbol) ? IOSTheme.accent : IOSTheme.textSecondary)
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

    // MARK: - Borderless Price Hero

    private var heroPriceHeader: some View {
        let changeColor = env.gainColor(for: vm.changePct)

        return VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: vm.symbol, size: 36)
                VStack(alignment: .leading, spacing: 2) {
                    Text(vm.symbol)
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                    Text("\(L10n.IOS.market) · \(IOSMarketInference.market(for: vm.symbol).uppercased())")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
                Spacer()
                if sl != nil || tp != nil {
                    IOSBadge(text: "SL/TP", color: IOSTheme.info)
                }
            }

            HStack(alignment: .firstTextBaseline, spacing: IOSSpacing.sm) {
                Text(vm.lastPrice > 0 ? IOSTheme.formatPrice(vm.lastPrice) : "—")
                    .font(IOSTheme.heroNumber)
                    .monospacedDigit()
                    .contentTransition(.numericText(value: vm.lastPrice))
                    .foregroundStyle(IOSTheme.text)
                Text(String(format: "%+.2f%%", vm.changePct))
                    .font(.system(size: 13, weight: .semibold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(changeColor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(changeColor.opacity(0.14), in: Capsule())
            }
            .padding(.top, 2)
        }
    }

    // MARK: - K-Line Chart Card

    private var klineCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                IOSSectionLabel(text: L10n.IOS.klineTitle)
                Spacer()
                if let lastBar = vm.candles.last {
                    Text("H \(IOSTheme.formatPrice(lastBar.high))  L \(IOSTheme.formatPrice(lastBar.low))")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }

            timeframeChips

            if vm.isInitialLoading {
                IOSSkeletonRows(count: 2)
            } else if vm.shouldShowCandlesEmptyState {
                IOSEmptyStateView(
                    title: L10n.IOS.klineTitle,
                    message: L10n.zh("当前周期暂无 K 线数据，可切换其他周期重试。", en: "No candles in this timeframe; try another interval."),
                    systemImage: "chart.xyaxis.line"
                )
            } else if !vm.candles.isEmpty {
                candleChart
            }
        }
        .iosCard()
    }

    private var timeframeChips: some View {
        HStack(spacing: 4) {
            ForEach(timeframes, id: \.self) { tf in
                let active = vm.timeframe == tf
                Button {
                    guard !active else { return }
                    IOSHaptics.selection()
                    Task { await vm.changeTimeframe(tf) }
                } label: {
                    Text(tf)
                        .font(.system(size: 12, weight: active ? .bold : .medium, design: .monospaced))
                        .foregroundStyle(active ? IOSTheme.text : IOSTheme.textSecondary)
                        .frame(maxWidth: .infinity, minHeight: 34)
                        .background {
                            if active {
                                Capsule()
                                    .fill(Color.white.opacity(0.13))
                                    .matchedGeometryEffect(id: "tfPill", in: tfNamespace)
                            }
                        }
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("tf-\(tf)")
            }
        }
        .padding(3)
        .background(Color.white.opacity(0.05), in: Capsule())
        .overlay(Capsule().stroke(IOSTheme.hairline, lineWidth: 0.5))
    }

    private var candleChart: some View {
        let bars = Array(vm.candles.suffix(80))
        let highs = bars.map(\.high)
        let lows = bars.map(\.low)
        let rawMin = min(lows.min() ?? 0, sl ?? .infinity)
        let rawMax = max(highs.max() ?? 1, tp ?? -.infinity)
        let minV = rawMin.isFinite ? rawMin : 0
        let maxV = rawMax.isFinite && rawMax > minV ? rawMax : minV * 1.01
        let upColor = env.gainUpColor
        let downColor = env.gainDownColor
        let slValue = sl
        let tpValue = tp

        return ZStack(alignment: .topTrailing) {
            Canvas { context, size in
                let w = size.width
                let h = size.height
                func yOf(_ price: Double) -> CGFloat {
                    guard maxV > minV else { return h / 2 }
                    let ratio = (price - minV) / (maxV - minV)
                    return h - CGFloat(ratio) * (h - 24) - 12
                }

                // Subtle horizontal reference gridlines
                for step in 1...3 {
                    let y = h * CGFloat(step) / 4.0
                    var grid = Path()
                    grid.move(to: CGPoint(x: 0, y: y))
                    grid.addLine(to: CGPoint(x: w, y: y))
                    context.stroke(grid, with: .color(Color.white.opacity(0.05)), lineWidth: 0.5)
                }

                let slot = w / CGFloat(max(1, bars.count))
                let bodyWidth = max(2, slot * 0.62)

                for (idx, bar) in bars.enumerated() {
                    let cx = CGFloat(idx) * slot + slot / 2
                    let color = bar.close >= bar.open ? upColor : downColor

                    var wick = Path()
                    wick.move(to: CGPoint(x: cx, y: yOf(bar.high)))
                    wick.addLine(to: CGPoint(x: cx, y: yOf(bar.low)))
                    context.stroke(wick, with: .color(color), lineWidth: 1)

                    let top = min(yOf(bar.open), yOf(bar.close))
                    let bottom = max(yOf(bar.open), yOf(bar.close))
                    let rect = CGRect(x: cx - bodyWidth / 2, y: top, width: bodyWidth, height: max(1.5, bottom - top))
                    context.fill(Path(roundedRect: rect, cornerRadius: 0.8), with: .color(color))
                }

                if let slVal = slValue, slVal >= minV * 0.98, slVal <= maxV * 1.02 {
                    var line = Path()
                    line.move(to: CGPoint(x: 0, y: yOf(slVal)))
                    line.addLine(to: CGPoint(x: w, y: yOf(slVal)))
                    context.stroke(line, with: .color(IOSTheme.riskDanger.opacity(0.85)), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))
                }

                if let tpVal = tpValue, tpVal >= minV * 0.98, tpVal <= maxV * 1.02 {
                    var line = Path()
                    line.move(to: CGPoint(x: 0, y: yOf(tpVal)))
                    line.addLine(to: CGPoint(x: w, y: yOf(tpVal)))
                    context.stroke(line, with: .color(upColor.opacity(0.85)), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))
                }
            }
            .frame(height: 248)

            // High / Low price tags
            VStack {
                Text(IOSTheme.formatPrice(maxV))
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.black.opacity(0.55), in: Capsule())
                Spacer()
                Text(IOSTheme.formatPrice(minV))
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Color.black.opacity(0.55), in: Capsule())
            }
            .padding(8)
        }
        .background(Color.black.opacity(0.32), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                .stroke(IOSTheme.hairline, lineWidth: 0.5)
        )
    }

    // MARK: - Related Signals

    private var relatedSignalsSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: "\(L10n.IOS.relatedSignals) (\(vm.signals.count))")
            VStack(spacing: 0) {
                let items = Array(vm.signals.prefix(10))
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, signal in
                    NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSBadge(
                                text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                                color: signal.isShort ? env.gainDownColor : env.gainUpColor
                            )
                            VStack(alignment: .leading, spacing: 2) {
                                Text(signal.displayThesis)
                                    .font(IOSTheme.bodyText)
                                    .foregroundStyle(IOSTheme.text)
                                    .lineLimit(2)
                                Text("\(L10n.IOS.confidence) \(signal.confidencePct)%")
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        .padding(.vertical, 10)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.iosCardPress)

                    if idx < items.count - 1 {
                        IOSHairlineDivider()
                    }
                }
            }
            .iosCard()
        }
    }

    // MARK: - Sticky Frosted Action Dock

    private var stickyActionDock: some View {
        HStack(spacing: IOSSpacing.sm) {
            Button {
                IOSHaptics.selection()
                env.present(.alertEditor(symbol: vm.symbol, referencePrice: vm.lastPrice > 0 ? vm.lastPrice : nil))
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "bell.badge")
                        .font(.system(size: 14, weight: .semibold))
                    Text(L10n.IOS.priceAlert)
                        .font(.system(size: 14, weight: .semibold))
                }
                .foregroundStyle(IOSTheme.text)
                .frame(maxWidth: .infinity, minHeight: 48)
                .background(Color.white.opacity(0.08), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                        .stroke(IOSTheme.hairline, lineWidth: 0.5)
                )
            }
            .buttonStyle(.iosCardPress)

            Button {
                IOSHaptics.selection()
                let side = vm.latestSignal.map { $0.isShort ? "sell" : "buy" } ?? "buy"
                env.openQuickFollow(
                    symbol: vm.symbol,
                    side: side,
                    referencePrice: vm.lastPrice > 0 ? vm.lastPrice : nil,
                    stopLoss: sl,
                    takeProfit: tp
                )
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "bolt.fill")
                        .font(.system(size: 14, weight: .bold))
                    Text(L10n.IOS.quickFollow)
                        .font(.system(size: 15, weight: .semibold))
                }
                .foregroundStyle(IOSTheme.onAccent)
                .frame(maxWidth: .infinity, minHeight: 48)
                .background(
                    LinearGradient(
                        colors: [env.accountMode.accentColor, env.accountMode.accentColor.opacity(0.84)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                )
            }
            .buttonStyle(.iosCardPress)
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.top, 12)
        .padding(.bottom, 10)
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

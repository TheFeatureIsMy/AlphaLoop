import SwiftUI

struct IOSSymbolDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: SymbolDetailViewModel
    @State private var debouncer = IOSDebouncer()

    private let timeframes = ["15m", "1h", "4h", "1d"]

    init(env: IOSAppEnvironment, inspection: IOSSymbolInspection) {
        self.env = env
        _vm = State(initialValue: SymbolDetailViewModel(env: env, inspection: inspection))
    }

    private var sl: Double? { vm.inspection.stopLoss ?? vm.latestSignal?.stopLoss }
    private var tp: Double? { vm.inspection.takeProfit ?? vm.latestSignal?.takeProfit }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners

                headerCard

                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack {
                        IOSSectionLabel(text: L10n.IOS.klineTitle)
                        Spacer()
                        Text(vm.timeframe)
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.accent)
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

                actionButtons

                if !vm.signals.isEmpty {
                    VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                        IOSSectionLabel(text: "\(L10n.IOS.relatedSignals) (\(vm.signals.count))")
                        ForEach(vm.signals.prefix(10)) { signal in
                            NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                                HStack(spacing: IOSSpacing.xs) {
                                    IOSBadge(
                                        text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                                        color: signal.isShort ? env.gainDownColor : env.gainUpColor
                                    )
                                    Text(signal.displayThesis)
                                        .font(IOSTheme.bodyText)
                                        .foregroundStyle(IOSTheme.text)
                                        .lineLimit(2)
                                    Spacer()
                                    Image(systemName: "chevron.right")
                                        .font(IOSTheme.captionText)
                                        .foregroundStyle(IOSTheme.textMuted)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .iosCard()
                        }
                    }
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .navigationTitle(vm.symbol)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    env.toggleFavorite(vm.symbol)
                    IOSHaptics.selection()
                } label: {
                    Image(systemName: env.favoriteSymbols.contains(vm.symbol) ? "heart.fill" : "heart")
                        .font(IOSTheme.cardTitle)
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

    private var headerCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(alignment: .firstTextBaseline, spacing: IOSSpacing.sm) {
                Text(vm.lastPrice > 0 ? IOSTheme.formatPrice(vm.lastPrice) : "—")
                    .font(IOSTheme.heroNumber)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
                PnLText(
                    value: vm.changePct,
                    color: env.gainColor(for: vm.changePct),
                    format: .percent,
                    font: IOSTheme.monoMetric
                )
            }
            Text("\(L10n.IOS.market): \(IOSMarketInference.market(for: vm.symbol).uppercased())")
                .font(IOSTheme.monoLabel)
                .foregroundStyle(IOSTheme.textMuted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .iosCard()
    }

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

    private var timeframeChips: some View {
        HStack(spacing: IOSSpacing.xs) {
            ForEach(timeframes, id: \.self) { tf in
                let active = vm.timeframe == tf
                Button {
                    guard !active else { return }
                    Task { await vm.changeTimeframe(tf) }
                } label: {
                    Text(tf)
                        .font(IOSTheme.mono)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(
                            active ? IOSTheme.accent.opacity(0.2) : IOSTheme.surface,
                            in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        )
                        .foregroundStyle(active ? IOSTheme.accent : IOSTheme.textSecondary)
                        .overlay(
                            RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                .stroke(active ? IOSTheme.accent.opacity(0.5) : IOSTheme.border, lineWidth: 1)
                        )
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("tf-\(tf)")
            }
        }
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

        return Canvas { context, size in
            let w = size.width
            let h = size.height
            func yOf(_ price: Double) -> CGFloat {
                guard maxV > minV else { return h / 2 }
                let ratio = (price - minV) / (maxV - minV)
                return h - CGFloat(ratio) * (h - 16) - 8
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
                context.fill(Path(rect), with: .color(color))
            }

            if let slVal = slValue, slVal >= minV * 0.98, slVal <= maxV * 1.02 {
                var line = Path()
                line.move(to: CGPoint(x: 0, y: yOf(slVal)))
                line.addLine(to: CGPoint(x: w, y: yOf(slVal)))
                context.stroke(line, with: .color(IOSTheme.riskDanger.opacity(0.8)), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))
            }

            if let tpVal = tpValue, tpVal >= minV * 0.98, tpVal <= maxV * 1.02 {
                var line = Path()
                line.move(to: CGPoint(x: 0, y: yOf(tpVal)))
                line.addLine(to: CGPoint(x: w, y: yOf(tpVal)))
                context.stroke(line, with: .color(upColor.opacity(0.8)), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))
            }
        }
        .frame(height: 240)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }

    private var actionButtons: some View {
        VStack(spacing: IOSSpacing.sm) {
            Button {
                let side = vm.latestSignal.map { $0.isShort ? "sell" : "buy" } ?? "buy"
                env.openQuickFollow(
                    symbol: vm.symbol,
                    side: side,
                    referencePrice: vm.lastPrice > 0 ? vm.lastPrice : nil,
                    stopLoss: sl,
                    takeProfit: tp
                )
            } label: {
                Text(L10n.IOS.quickFollow)
            }
            .buttonStyle(.iosPrimary)

            Button {
                env.present(.alertEditor(symbol: vm.symbol, referencePrice: vm.lastPrice > 0 ? vm.lastPrice : nil))
            } label: {
                Text(L10n.IOS.priceAlert)
            }
            .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
        }
    }
}

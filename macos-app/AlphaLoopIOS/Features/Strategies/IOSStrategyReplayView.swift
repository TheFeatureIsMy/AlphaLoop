import SwiftUI

struct IOSStrategyReplayView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var symbol = "BTC/USDT"
    @State private var entryText = "68000"
    @State private var tpText = "71400"
    @State private var replaySeed = Date()

    private let presetSymbols = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]

    init(env: IOSAppEnvironment) {
        self.env = env
    }

    private var entryPrice: Double { Double(entryText) ?? 68000 }
    private var takeProfit: Double { Double(tpText) ?? 71400 }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                IOSStatusBanner(message: L10n.IOS.replayDisclaimer, kind: .info)

                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack {
                        IOSSectionLabel(text: symbol)
                        Spacer()
                        Button {
                            replaySeed = Date()
                        } label: {
                            Label(L10n.zh("重新播放", en: "Replay"), systemImage: "arrow.clockwise")
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.accent)
                                .frame(minHeight: 44)
                        }
                    }

                    IOSStrategyReplayCanvas(
                        symbol: symbol,
                        entryPrice: entryPrice,
                        takeProfit: takeProfit,
                        replaySeed: replaySeed,
                        accentColor: IOSTheme.accent,
                        upColor: env.gainUpColor
                    )
                }
                .iosCard()

                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    IOSSectionLabel(text: L10n.zh("示意标的与价位", en: "Illustrative Symbol & Prices"))
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: IOSSpacing.xs) {
                            ForEach(presetSymbols, id: \.self) { item in
                                Button {
                                    symbol = item
                                    replaySeed = Date()
                                } label: {
                                    Text(item)
                                        .font(IOSTheme.mono)
                                        .padding(.horizontal, IOSSpacing.sm)
                                        .frame(minHeight: 44)
                                        .background(
                                            item == symbol ? IOSTheme.accent.opacity(0.18) : IOSTheme.surface,
                                            in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                        )
                                        .foregroundStyle(item == symbol ? IOSTheme.accent : IOSTheme.textSecondary)
                                        .overlay(
                                            RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                                .stroke(item == symbol ? IOSTheme.accent.opacity(0.5) : IOSTheme.border, lineWidth: 1)
                                        )
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }

                    HStack(spacing: IOSSpacing.sm) {
                        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                            Text(L10n.IOS.entryPrice)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                            TextField("68000", text: $entryText)
                                .keyboardType(.decimalPad)
                                .font(IOSTheme.monoMetric)
                                .foregroundStyle(IOSTheme.text)
                                .padding(.horizontal, IOSSpacing.sm)
                                .frame(minHeight: 44)
                                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                        }
                        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                            Text(L10n.IOS.takeProfit)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                            TextField("71400", text: $tpText)
                                .keyboardType(.decimalPad)
                                .font(IOSTheme.monoMetric)
                                .foregroundStyle(IOSTheme.text)
                                .padding(.horizontal, IOSSpacing.sm)
                                .frame(minHeight: 44)
                                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                        }
                    }
                }
                .iosCard()

                VStack(spacing: IOSSpacing.sm) {
                    Button {
                        let stop = entryPrice * 0.97
                        env.openQuickFollow(
                            symbol: symbol,
                            side: "buy",
                            referencePrice: entryPrice,
                            stopLoss: stop > 0 ? stop : nil,
                            takeProfit: takeProfit > 0 ? takeProfit : nil
                        )
                    } label: {
                        Text(L10n.IOS.quickFollow)
                    }
                    .buttonStyle(.iosPrimary)

                    Button {
                        env.inspectSymbol(
                            symbol,
                            entryPrice: entryPrice,
                            stopLoss: entryPrice * 0.97,
                            takeProfit: takeProfit
                        )
                    } label: {
                        Text(L10n.IOS.klineTitle)
                    }
                    .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .navigationTitle(L10n.IOS.strategyReplay)
        .navigationBarTitleDisplayMode(.inline)
    }
}

struct IOSStrategyReplayCanvas: View {
    let symbol: String
    let entryPrice: Double
    let takeProfit: Double
    let replaySeed: Date
    let accentColor: Color
    var upColor: Color = IOSTheme.bull

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let elapsed = max(0, timeline.date.timeIntervalSince(replaySeed))
            let cycle = elapsed.truncatingRemainder(dividingBy: 8.5)
            let phaseIdx = cycle < 1.8 ? 0 : (cycle < 3.0 ? 1 : (cycle < 6.8 ? 2 : 3))
            let progress = phaseIdx == 0 ? 0.0 : (phaseIdx == 1 ? (cycle - 1.8) / 1.2 * 0.16 : (phaseIdx == 2 ? 0.16 + ((cycle - 3.0) / 3.8) * 0.84 : 1.0))
            let labels = [
                L10n.zh("雷达扫描结构", en: "Radar Scanning Structure"),
                L10n.zh("准星锁价入场", en: "Precision Entry"),
                L10n.zh("盈利爬升 · 止损盾上移", en: "Profit Run · Trailing Stop"),
                L10n.zh("触及止盈 · 落袋结算", en: "Target Hit · Settled"),
            ]

            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                    .fill(Color(hex: "07090D"))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                            .stroke(IOSTheme.border, lineWidth: 1)
                    )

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
                    tpLine.move(to: CGPoint(x: IOSSpacing.sm, y: tpY))
                    tpLine.addLine(to: CGPoint(x: w - IOSSpacing.sm, y: tpY))
                    context.stroke(tpLine, with: .color(upColor.opacity(0.45)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))

                    let samples = 60
                    var pts: [CGPoint] = []
                    for i in 0..<samples {
                        let f = Double(i) / Double(samples - 1)
                        let lt = f * cycle
                        let n: Double
                        if lt < 1.8 {
                            n = 0.26 + sin(lt * 4.5) * 0.025
                        } else if lt < 3.0 {
                            n = 0.28 + ((lt - 1.8) / 1.2) * 0.10
                        } else if lt < 6.8 {
                            let p = (lt - 3.0) / 3.8
                            n = 0.38 + p * 0.50 + sin(p * .pi * 4) * 0.03
                        } else {
                            n = 0.90
                        }
                        pts.append(CGPoint(x: IOSSpacing.sm + CGFloat(f) * (w - 32), y: yOf(n)))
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
                                Gradient(colors: [upColor.opacity(0.28), .clear]),
                                startPoint: CGPoint(x: 0, y: tpY),
                                endPoint: CGPoint(x: 0, y: entryY)
                            )
                        )
                    }

                    var line = Path()
                    line.move(to: first)
                    for p in pts.dropFirst() { line.addLine(to: p) }
                    context.stroke(
                        line,
                        with: .color(phaseIdx == 0 ? accentColor : upColor),
                        style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round)
                    )

                    let dot = Path(ellipseIn: CGRect(x: head.x - 3.5, y: head.y - 3.5, width: 7, height: 7))
                    context.fill(dot, with: .color(IOSTheme.platinum))
                }

                VStack {
                    HStack {
                        Text(labels[phaseIdx])
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(phaseIdx >= 2 ? upColor : accentColor)
                        Spacer()
                        Text(String(format: "+%.2fR", progress * 2.2))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .monospacedDigit()
                    }
                    .padding(.horizontal, IOSSpacing.sm)
                    .padding(.top, IOSSpacing.xs)
                    Spacer()
                }
            }
        }
        .frame(height: 220)
    }
}

import ActivityKit
import SwiftUI
import WidgetKit

@main
struct AlphaLoopLiveActivityBundle: WidgetBundle {
    var body: some Widget {
        AlphaLoopCockpitWidget()
        AlphaLoopTradingLiveActivity()
    }
}

// MARK: - Home Screen Cockpit Widget (Small & Medium — Apple Editorial Finance)

private struct CockpitWidgetPayload: Codable {
    let accountMode: String
    let equity: Double
    let dailyPnl: Double
    let unrealizedPnl: Double
    let openPositions: Int
    let runningBots: Int
    let totalBots: Int
    let riskState: String
    let isLocked: Bool
    let topSymbol: String
    let updatedAt: Date
}

private struct CockpitWidgetEntry: TimelineEntry {
    let date: Date
    let payload: CockpitWidgetPayload?
}

private struct CockpitWidgetProvider: TimelineProvider {
    private let key = "alphaloop.widget.cockpit.v1"

    func placeholder(in context: Context) -> CockpitWidgetEntry {
        CockpitWidgetEntry(date: Date(), payload: Self.sample)
    }

    func getSnapshot(in context: Context, completion: @escaping (CockpitWidgetEntry) -> Void) {
        completion(CockpitWidgetEntry(date: Date(), payload: loadPayload() ?? Self.sample))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<CockpitWidgetEntry>) -> Void) {
        let entry = CockpitWidgetEntry(date: Date(), payload: loadPayload())
        let next = Calendar.current.date(byAdding: .minute, value: 15, to: Date()) ?? Date().addingTimeInterval(900)
        completion(Timeline(entries: [entry], policy: .after(next)))
    }

    private func loadPayload() -> CockpitWidgetPayload? {
        if let shared = UserDefaults(suiteName: "group.com.alphaloop.ios"),
           let data = shared.data(forKey: key),
           let decoded = try? JSONDecoder().decode(CockpitWidgetPayload.self, from: data) {
            return decoded
        }
        if let data = UserDefaults.standard.data(forKey: key),
           let decoded = try? JSONDecoder().decode(CockpitWidgetPayload.self, from: data) {
            return decoded
        }
        return nil
    }

    private static let sample = CockpitWidgetPayload(
        accountMode: "paper",
        equity: 105372.10,
        dailyPnl: 286.40,
        unrealizedPnl: 521.60,
        openPositions: 2,
        runningBots: 1,
        totalBots: 2,
        riskState: "normal",
        isLocked: false,
        topSymbol: "BTC/USDT",
        updatedAt: Date()
    )
}

struct AlphaLoopCockpitWidget: Widget {
    let kind: String = "AlphaLoopCockpitWidget"

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: CockpitWidgetProvider()) { entry in
            CockpitWidgetView(entry: entry)
                .containerBackground(for: .widget) {
                    Color.black
                }
        }
        .configurationDisplayName("AlphaLoop 态势")
        .description("主屏实时查看账户净值、今日盈亏、运行策略与风控状态。")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

private struct CockpitWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: CockpitWidgetEntry

    private var green: Color { Color(red: 0.19, green: 0.82, blue: 0.35) }
    private var red: Color { Color(red: 1.0, green: 0.27, blue: 0.23) }

    var body: some View {
        let p = entry.payload
        let pnl = p?.dailyPnl ?? 0
        let pnlColor = pnl >= 0 ? green : red

        if family == .systemMedium {
            HStack(spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(p?.isLocked == true ? red : green)
                            .frame(width: 6, height: 6)
                        Text(p?.accountMode == "live" ? "实盘" : "模拟盘")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.secondary)
                    }
                    Text(formatUSD(p?.equity ?? 0, signed: false))
                        .font(.system(size: 24, weight: .bold))
                        .tracking(-0.6)
                        .foregroundStyle(.white)
                        .monospacedDigit()
                        .minimumScaleFactor(0.75)
                        .lineLimit(1)
                    Text("\(formatUSD(pnl, signed: true)) 今日")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(pnlColor)
                        .monospacedDigit()
                    Spacer(minLength: 0)
                    Text(p?.isLocked == true ? "风控已锁定" : "风控正常")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(p?.isLocked == true ? red : .secondary)
                }

                Spacer(minLength: 0)

                VStack(alignment: .trailing, spacing: 8) {
                    metricRow("持仓", "\(p?.openPositions ?? 0) 笔")
                    metricRow("策略", "\(p?.runningBots ?? 0)/\(p?.totalBots ?? 0) 运行")
                    metricRow("浮盈", formatUSD(p?.unrealizedPnl ?? 0, signed: true), color: (p?.unrealizedPnl ?? 0) >= 0 ? green : red)
                    Spacer(minLength: 0)
                    Link(destination: URL(string: "alphaloop://shield")!) {
                        Text("风控防线")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.black)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 5)
                            .background(Color.white, in: Capsule())
                    }
                }
            }
            .widgetURL(URL(string: "alphaloop://pulse"))
        } else {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(p?.accountMode == "live" ? "实盘" : "模拟盘")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                    Spacer()
                    Circle()
                        .fill(p?.isLocked == true ? red : green)
                        .frame(width: 6, height: 6)
                }
                Spacer(minLength: 0)
                Text(formatUSD(p?.equity ?? 0, signed: false))
                    .font(.system(size: 21, weight: .bold))
                    .tracking(-0.5)
                    .foregroundStyle(.white)
                    .monospacedDigit()
                    .minimumScaleFactor(0.7)
                    .lineLimit(1)
                Text(formatUSD(pnl, signed: true))
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(pnlColor)
                    .monospacedDigit()
                Text("\(p?.openPositions ?? 0) 持仓 · \(p?.runningBots ?? 0) 策略")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            }
            .widgetURL(URL(string: "alphaloop://pulse"))
        }
    }

    private func metricRow(_ label: String, _ value: String, color: Color = .white) -> some View {
        HStack(spacing: 8) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 12, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(color)
        }
    }

    private func formatUSD(_ value: Double, signed: Bool) -> String {
        let absVal = abs(value)
        let prefix = signed ? (value > 0 ? "+$" : (value < 0 ? "-$" : "$")) : (value < 0 ? "-$" : "$")
        if absVal >= 1_000_000 { return String(format: "%@%.2fM", prefix, absVal / 1_000_000) }
        return "\(prefix)\(absVal.formatted(.number.grouping(.automatic).precision(.fractionLength(2))))"
    }
}

// MARK: - Swiss-Precision Dynamic Island & Lock Screen Live Activity

struct AlphaLoopTradingLiveActivity: Widget {
    private let bullColor = Color(red: 0.19, green: 0.82, blue: 0.35)
    private let bearColor = Color(red: 1.0, green: 0.27, blue: 0.23)

    var body: some WidgetConfiguration {
        ActivityConfiguration(for: AlphaLoopTradingAttributes.self) { context in
            lockScreenBanner(context: context)
                .activityBackgroundTint(Color.black.opacity(0.92))
                .activitySystemActionForegroundColor(Color.white)
        } dynamicIsland: { context in
            let pnlColor = context.state.unrealizedPnl >= 0 ? bullColor : bearColor

            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(context.state.isLocked ? bearColor : pnlColor)
                            .frame(width: 7, height: 7)
                        Text(context.attributes.accountMode == "live" ? "实盘" : "模拟盘")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.secondary)
                    }
                    .padding(.leading, 4)
                }

                DynamicIslandExpandedRegion(.trailing) {
                    Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(pnlColor)
                        .monospacedDigit()
                        .padding(.trailing, 4)
                }

                DynamicIslandExpandedRegion(.center) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(formatCompactUSD(context.state.equity, signed: false))
                            .font(.system(size: 22, weight: .bold))
                            .tracking(-0.5)
                            .foregroundStyle(.white)
                            .monospacedDigit()
                        Text("\(context.state.openPositions) 持仓")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(.secondary)
                    }
                }

                DynamicIslandExpandedRegion(.bottom) {
                    HStack(spacing: 8) {
                        HStack(spacing: 5) {
                            Text(context.state.topSymbol.isEmpty ? "空仓观察" : context.state.topSymbol)
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(.white)
                            if !context.state.topSymbol.isEmpty {
                                Text(String(format: "%+.2f%%", context.state.topSymbolPnlPct))
                                    .font(.system(size: 12, weight: .semibold))
                                    .foregroundStyle(context.state.topSymbolPnlPct >= 0 ? bullColor : bearColor)
                                    .monospacedDigit()
                            }
                        }
                        Spacer()
                        Link(destination: URL(string: "alphaloop://strategies")!) {
                            Text("策略")
                                .font(.system(size: 12, weight: .semibold))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 5)
                                .background(Color.white, in: Capsule())
                                .foregroundStyle(.black)
                        }
                        Link(destination: URL(string: "alphaloop://shield")!) {
                            Text("风控")
                                .font(.system(size: 12, weight: .semibold))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 5)
                                .background(bearColor.opacity(0.22), in: Capsule())
                                .foregroundStyle(bearColor)
                        }
                    }
                    .padding(.top, 4)
                }
            } compactLeading: {
                HStack(spacing: 4) {
                    Circle()
                        .fill(context.state.isLocked ? bearColor : bullColor)
                        .frame(width: 6, height: 6)
                    Text(context.state.topSymbol.isEmpty ? "AL" : context.state.topSymbol.replacingOccurrences(of: "/USDT", with: ""))
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }
            } compactTrailing: {
                Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(pnlColor)
                    .monospacedDigit()
            } minimal: {
                Image(systemName: context.state.isLocked ? "exclamationmark.shield.fill" : "waveform.path.ecg")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(context.state.isLocked ? bearColor : pnlColor)
            }
            .widgetURL(URL(string: "alphaloop://pulse"))
        }
    }

    private func lockScreenBanner(context: ActivityViewContext<AlphaLoopTradingAttributes>) -> some View {
        let pnlColor = context.state.unrealizedPnl >= 0 ? bullColor : bearColor

        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(context.attributes.accountMode == "live" ? "AlphaLoop · 实盘" : "AlphaLoop · 模拟盘")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Text(context.state.isLocked ? "风控已锁定" : "风控正常")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(context.state.isLocked ? bearColor : bullColor)
            }

            HStack(alignment: .firstTextBaseline) {
                Text(formatCompactUSD(context.state.equity, signed: false))
                    .font(.system(size: 26, weight: .bold))
                    .tracking(-0.6)
                    .foregroundStyle(.white)
                    .monospacedDigit()
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(pnlColor)
                        .monospacedDigit()
                    Text("\(context.state.openPositions) 持仓 · \(context.state.topSymbol.isEmpty ? "空仓" : context.state.topSymbol)")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(16)
    }

    private func formatCompactUSD(_ value: Double, signed: Bool) -> String {
        let absVal = abs(value)
        let prefix = signed ? (value > 0 ? "+$" : (value < 0 ? "-$" : "$")) : (value < 0 ? "-$" : "$")
        if absVal >= 100_000 {
            return String(format: "%@%.1fk", prefix, absVal / 1000)
        }
        return String(format: "%@%.0f", prefix, absVal)
    }
}

import ActivityKit
import SwiftUI
import WidgetKit

@main
struct AlphaLoopLiveActivityBundle: WidgetBundle {
    var body: some Widget {
        AlphaLoopTradingLiveActivity()
    }
}

struct AlphaLoopTradingLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: AlphaLoopTradingAttributes.self) { context in
            // Lock Screen / StandBy Live Activity Banner
            lockScreenBanner(context: context)
                .activityBackgroundTint(Color(red: 0.04, green: 0.05, blue: 0.08).opacity(0.88))
                .activitySystemActionForegroundColor(Color(red: 0.90, green: 0.66, blue: 0.24))
        } dynamicIsland: { context in
            let pnlColor = context.state.unrealizedPnl >= 0
                ? Color(red: 0.08, green: 0.78, blue: 0.47)
                : Color(red: 0.94, green: 0.27, blue: 0.35)
            let accent = Color(red: 0.90, green: 0.66, blue: 0.24)

            return DynamicIsland {
                // Expanded Dynamic Island Cockpit
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(context.state.isLocked ? Color.red : pnlColor)
                            .frame(width: 8, height: 8)
                        Text(context.attributes.accountMode.uppercased())
                            .font(.system(size: 11, weight: .heavy, design: .monospaced))
                            .foregroundStyle(accent)
                    }
                    .padding(.leading, 4)
                }

                DynamicIslandExpandedRegion(.trailing) {
                    Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                        .font(.system(size: 15, weight: .bold, design: .monospaced))
                        .foregroundStyle(pnlColor)
                        .monospacedDigit()
                        .padding(.trailing, 4)
                }

                DynamicIslandExpandedRegion(.center) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(formatCompactUSD(context.state.equity, signed: false))
                            .font(.system(size: 20, weight: .bold, design: .rounded))
                            .foregroundStyle(.white)
                            .monospacedDigit()
                        Text("\(context.state.openPositions) 持仓")
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                            .foregroundStyle(.secondary)
                    }
                }

                DynamicIslandExpandedRegion(.bottom) {
                    HStack(spacing: 8) {
                        HStack(spacing: 5) {
                            Text(context.state.topSymbol.isEmpty ? "空仓观察" : context.state.topSymbol)
                                .font(.system(size: 12, weight: .bold, design: .monospaced))
                                .foregroundStyle(.white)
                            if !context.state.topSymbol.isEmpty {
                                Text(String(format: "%+.2f%%", context.state.topSymbolPnlPct))
                                    .font(.system(size: 11, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(context.state.topSymbolPnlPct >= 0 ? Color(red: 0.08, green: 0.78, blue: 0.47) : Color(red: 0.94, green: 0.27, blue: 0.35))
                                    .monospacedDigit()
                            }
                        }
                        Spacer()
                        Link(destination: URL(string: "alphaloop://trade")!) {
                            Label("交易台", systemImage: "bolt.fill")
                                .font(.system(size: 11, weight: .bold))
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(accent.opacity(0.24))
                                .foregroundStyle(accent)
                                .clipShape(Capsule())
                        }
                        Link(destination: URL(string: "alphaloop://shield")!) {
                            Label("风控", systemImage: "shield.lefthalf.filled")
                                .font(.system(size: 11, weight: .bold))
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(Color.red.opacity(0.24))
                                .foregroundStyle(Color(red: 0.94, green: 0.27, blue: 0.35))
                                .clipShape(Capsule())
                        }
                    }
                    .padding(.top, 4)
                }
            } compactLeading: {
                HStack(spacing: 4) {
                    Circle()
                        .fill(context.state.isLocked ? Color.red : accent)
                        .frame(width: 6, height: 6)
                    Text(context.state.topSymbol.isEmpty ? "AL" : context.state.topSymbol.replacingOccurrences(of: "/USDT", with: ""))
                        .font(.system(size: 11, weight: .bold, design: .monospaced))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                }
            } compactTrailing: {
                Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                    .font(.system(size: 12, weight: .bold, design: .monospaced))
                    .foregroundStyle(pnlColor)
                    .monospacedDigit()
            } minimal: {
                Image(systemName: context.state.isLocked ? "exclamationmark.shield.fill" : "waveform.path.ecg")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(context.state.isLocked ? .red : pnlColor)
            }
            .widgetURL(URL(string: "alphaloop://pulse"))
        }
    }

    private func lockScreenBanner(context: ActivityViewContext<AlphaLoopTradingAttributes>) -> some View {
        let pnlColor = context.state.unrealizedPnl >= 0
            ? Color(red: 0.08, green: 0.78, blue: 0.47)
            : Color(red: 0.94, green: 0.27, blue: 0.35)
        let accent = Color(red: 0.90, green: 0.66, blue: 0.24)

        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                HStack(spacing: 6) {
                    Image(systemName: "waveform.path.ecg")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundStyle(accent)
                    Text("ALPHALOOP · \(context.attributes.accountMode.uppercased())")
                        .font(.system(size: 11, weight: .heavy, design: .monospaced))
                        .foregroundStyle(accent)
                }
                Spacer()
                Text(context.state.isLocked ? "已锁仓" : context.state.riskState.uppercased())
                    .font(.system(size: 10, weight: .bold, design: .monospaced))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background((context.state.isLocked ? Color.red : pnlColor).opacity(0.2))
                    .foregroundStyle(context.state.isLocked ? .red : pnlColor)
                    .clipShape(Capsule())
            }

            HStack(alignment: .firstTextBaseline) {
                Text(formatCompactUSD(context.state.equity, signed: false))
                    .font(.system(size: 24, weight: .bold, design: .rounded))
                    .foregroundStyle(.white)
                    .monospacedDigit()
                Spacer()
                VStack(alignment: .trailing, spacing: 1) {
                    Text(formatCompactUSD(context.state.unrealizedPnl, signed: true))
                        .font(.system(size: 16, weight: .bold, design: .monospaced))
                        .foregroundStyle(pnlColor)
                        .monospacedDigit()
                    Text("\(context.state.openPositions) 活跃持仓 · \(context.state.topSymbol.isEmpty ? "空仓" : context.state.topSymbol)")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(14)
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

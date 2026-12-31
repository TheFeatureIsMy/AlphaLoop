import Charts
import SwiftUI

// MARK: - Interactive Equity Curve Chart (Swift Charts + Touch Scrub + Haptic Ticks)

struct IOSInteractiveEquityChart: View {
    let points: [IOSJournalEquityPoint]
    let usePaper: Bool
    let accentColor: Color
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear

    @State private var selectedDate: String?

    private var activePoint: IOSJournalEquityPoint? {
        guard let selectedDate else { return nil }
        return points.first { $0.date == selectedDate }
    }

    private func equity(of p: IOSJournalEquityPoint) -> Double {
        usePaper ? p.paperEquityUsd : p.totalEquityUsd
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let pt = activePoint {
                HStack {
                    Text(pt.date)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                    Spacer()
                    Text(IOSTheme.formatUSD(equity(of: pt)))
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.platinum)
                        .monospacedDigit()
                    Text(IOSTheme.formatUSD(pt.dailyPnlUsd, signed: true))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(pt.dailyPnlUsd >= 0 ? upColor : downColor)
                        .monospacedDigit()
                }
            }

            if points.count >= 2 {
                let vals = points.map(equity(of:))
                let minV = (vals.min() ?? 0) * 0.995
                let maxV = (vals.max() ?? 1) * 1.005

                Chart(points) { pt in
                    let val = equity(of: pt)
                    AreaMark(
                        x: .value("Date", pt.date),
                        yStart: .value("Base", minV),
                        yEnd: .value("Equity", val)
                    )
                    .interpolationMethod(.catmullRom)
                    .foregroundStyle(
                        LinearGradient(
                            colors: [accentColor.opacity(0.32), accentColor.opacity(0.01)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )

                    LineMark(
                        x: .value("Date", pt.date),
                        y: .value("Equity", val)
                    )
                    .interpolationMethod(.catmullRom)
                    .lineStyle(StrokeStyle(lineWidth: 2.2, lineCap: .round))
                    .foregroundStyle(accentColor)

                    if let sel = activePoint, sel.date == pt.date {
                        RuleMark(x: .value("Selected", sel.date))
                            .foregroundStyle(IOSTheme.platinum.opacity(0.35))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                        PointMark(
                            x: .value("Date", pt.date),
                            y: .value("Equity", val)
                        )
                        .symbolSize(48)
                        .foregroundStyle(IOSTheme.platinum)
                    }
                }
                .chartYScale(domain: minV...max(maxV, minV + 1))
                .chartXAxis(.hidden)
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { value in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                            .foregroundStyle(IOSTheme.border)
                        AxisValueLabel {
                            if let d = value.as(Double.self) {
                                Text(IOSTheme.formatUSD(d))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                }
                .chartXSelection(value: $selectedDate)
                .onChange(of: selectedDate) { _, newVal in
                    if newVal != nil { IOSHaptics.selection() }
                }
                .frame(height: 138)
            } else {
                Text("积累 2 日以上快照后自动绘制交互式资金曲线（支持长按滑动查历史）。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.vertical, 10)
            }
        }
    }
}

// MARK: - Interactive Daily PnL Bar Chart (Swift Charts)

struct IOSDailyPnlBarChart: View {
    let days: [IOSJournalCalendarDay]
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear

    @State private var selectedDate: String?

    private var activeDay: IOSJournalCalendarDay? {
        guard let selectedDate else { return nil }
        return days.first { $0.date == selectedDate }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let day = activeDay {
                HStack {
                    Text(day.date).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
                    Spacer()
                    Text(IOSTheme.formatUSD(day.pnlUsd, signed: true))
                        .font(IOSTheme.mono)
                        .foregroundStyle(day.pnlUsd >= 0 ? upColor : downColor)
                        .monospacedDigit()
                    Text("\(day.trades) 笔 / 胜 \(day.wins)")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            if !days.isEmpty {
                Chart(days.suffix(14)) { day in
                    BarMark(
                        x: .value("Date", String(day.date.suffix(5))),
                        y: .value("PnL", day.pnlUsd)
                    )
                    .foregroundStyle(day.pnlUsd >= 0 ? upColor : downColor)
                    .cornerRadius(4)
                }
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                        AxisValueLabel()
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { _ in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5))
                            .foregroundStyle(IOSTheme.border)
                        AxisValueLabel()
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .chartXSelection(value: $selectedDate)
                .onChange(of: selectedDate) { _, newVal in
                    if newVal != nil { IOSHaptics.selection() }
                }
                .frame(height: 120)
            }
        }
    }
}

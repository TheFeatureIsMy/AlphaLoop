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

// MARK: - 21-Day Interactive Quant PnL Calendar Heatmap

struct IOSPnlCalendarHeatmap: View {
    let days: [IOSJournalCalendarDay]
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear

    @State private var selectedDate: String?

    private var recentDays: [IOSJournalCalendarDay] {
        Array(days.suffix(21))
    }

    private var activeDay: IOSJournalCalendarDay? {
        if let selectedDate, let found = recentDays.first(where: { $0.date == selectedDate }) {
            return found
        }
        return recentDays.last
    }

    private var maxAbsPnl: Double {
        max(1.0, recentDays.map { abs($0.pnlUsd) }.max() ?? 1.0)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(alignment: .firstTextBaseline) {
                Text(L10n.zh("近 21 日盈亏热力复盘", en: "21-Day PnL Heatmap"))
                    .font(IOSTheme.sectionTitle)
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                if let active = activeDay {
                    HStack(spacing: IOSSpacing.xs) {
                        Text(String(active.date.suffix(5)))
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                        Text(IOSTheme.formatUSD(active.pnlUsd, signed: true))
                            .font(IOSTheme.monoLabel)
                            .monospacedDigit()
                            .foregroundStyle(active.pnlUsd > 0 ? upColor : (active.pnlUsd < 0 ? downColor : IOSTheme.textSecondary))
                        Text("\(active.trades)笔")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
            }

            LazyVGrid(
                columns: Array(repeating: GridItem(.flexible(), spacing: 5), count: 7),
                spacing: 5
            ) {
                ForEach(recentDays) { day in
                    let isSelected = activeDay?.date == day.date
                    let intensity = min(1.0, max(0.18, abs(day.pnlUsd) / maxAbsPnl))
                    let tileBg: Color = {
                        if day.pnlUsd > 0 { return upColor.opacity(0.10 + intensity * 0.24) }
                        if day.pnlUsd < 0 { return downColor.opacity(0.10 + intensity * 0.24) }
                        return Color.white.opacity(0.04)
                    }()
                    let tileFg: Color = day.pnlUsd > 0 ? upColor : (day.pnlUsd < 0 ? downColor : IOSTheme.textMuted)

                    Button {
                        IOSHaptics.selection()
                        selectedDate = day.date
                    } label: {
                        Text(shortPnl(day.pnlUsd))
                            .font(.system(size: 10, weight: .semibold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(tileFg)
                            .lineLimit(1)
                            .minimumScaleFactor(0.65)
                            .frame(maxWidth: .infinity)
                            .frame(height: 36)
                            .background(tileBg, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 7, style: .continuous)
                                    .stroke(isSelected ? IOSTheme.platinum.opacity(0.85) : IOSTheme.hairline, lineWidth: isSelected ? 1.2 : 0.5)
                            )
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private func shortPnl(_ value: Double) -> String {
        if abs(value) < 0.5 { return "0" }
        let sign = value > 0 ? "+" : "-"
        let v = abs(value)
        if v >= 1000 { return String(format: "%@%.1fk", sign, v / 1000) }
        return String(format: "%@%.0f", sign, v)
    }
}

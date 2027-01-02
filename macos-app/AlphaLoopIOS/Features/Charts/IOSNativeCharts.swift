import Charts
import SwiftUI

// MARK: - Interactive Equity Curve Chart (Swift Charts + Range Selector + Touch Scrub + Haptic Ticks)

struct IOSInteractiveEquityChart: View {
    enum RangeOption: String, CaseIterable, Identifiable {
        case d7 = "7D"
        case d14 = "14D"
        case d30 = "30D"
        case all = "ALL"

        var id: String { rawValue }
        var limit: Int? {
            switch self {
            case .d7: return 7
            case .d14: return 14
            case .d30: return 30
            case .all: return nil
            }
        }
    }

    let points: [IOSJournalEquityPoint]
    let usePaper: Bool
    let accentColor: Color
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear

    @State private var selectedDate: String?
    @State private var range: RangeOption = .all

    private var visiblePoints: [IOSJournalEquityPoint] {
        guard let limit = range.limit, points.count > limit else { return points }
        return Array(points.suffix(limit))
    }

    private var activePoint: IOSJournalEquityPoint? {
        guard let selectedDate else { return nil }
        return visiblePoints.first { $0.date == selectedDate }
    }

    private func equity(of p: IOSJournalEquityPoint) -> Double {
        usePaper ? p.paperEquityUsd : p.totalEquityUsd
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let pt = activePoint {
                HStack(spacing: 8) {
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
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(Color.white.opacity(0.06), in: Capsule())
            }

            if visiblePoints.count >= 2 {
                let vals = visiblePoints.map(equity(of:))
                let rawMin = vals.min() ?? 0
                let rawMax = vals.max() ?? 1
                let pad = max((rawMax - rawMin) * 0.14, max(abs(rawMax) * 0.003, 1.0))
                let minV = rawMin - pad
                let maxV = rawMax + pad
                let startEquity = vals.first ?? rawMin
                let endEquity = vals.last ?? rawMax
                let trendColor = endEquity >= startEquity ? upColor : downColor

                Chart(visiblePoints) { pt in
                    let val = equity(of: pt)

                    // Subtle starting equity baseline
                    RuleMark(y: .value("Start", startEquity))
                        .foregroundStyle(Color.white.opacity(0.10))
                        .lineStyle(StrokeStyle(lineWidth: 0.75, dash: [4, 4]))

                    AreaMark(
                        x: .value("Date", pt.date),
                        yStart: .value("Base", minV),
                        yEnd: .value("Equity", val)
                    )
                    .interpolationMethod(.catmullRom)
                    .foregroundStyle(
                        LinearGradient(
                            colors: [trendColor.opacity(0.28), trendColor.opacity(0.0)],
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
                    .foregroundStyle(trendColor)

                    if let sel = activePoint, sel.date == pt.date {
                        RuleMark(x: .value("Selected", sel.date))
                            .foregroundStyle(IOSTheme.platinum.opacity(0.35))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                        PointMark(
                            x: .value("Date", pt.date),
                            y: .value("Equity", val)
                        )
                        .symbolSize(52)
                        .foregroundStyle(IOSTheme.platinum)
                    }
                }
                .chartYScale(domain: minV...max(maxV, minV + 1))
                .chartXAxis(.hidden)
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { value in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3, 3]))
                            .foregroundStyle(IOSTheme.hairline)
                        AxisValueLabel {
                            if let d = value.as(Double.self) {
                                Text(shortUSD(d))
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
                .frame(height: 146)

                if points.count >= 8 {
                    HStack(spacing: 6) {
                        ForEach(RangeOption.allCases) { option in
                            let active = range == option
                            Button {
                                IOSHaptics.selection()
                                withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) {
                                    range = option
                                    selectedDate = nil
                                }
                            } label: {
                                Text(option.rawValue)
                                    .font(.system(size: 11, weight: active ? .bold : .medium, design: .monospaced))
                                    .foregroundStyle(active ? IOSTheme.text : IOSTheme.textMuted)
                                    .padding(.horizontal, 10)
                                    .padding(.vertical, 5)
                                    .background(
                                        active ? Color.white.opacity(0.12) : Color.clear,
                                        in: Capsule()
                                    )
                            }
                            .buttonStyle(.plain)
                        }
                        Spacer()
                        Text(L10n.zh("长按拖动查历史", en: "Drag to inspect"))
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    .padding(.top, 2)
                }
            } else {
                HStack(spacing: 8) {
                    Image(systemName: "chart.xyaxis.line")
                        .font(.system(size: 14))
                        .foregroundStyle(IOSTheme.textMuted)
                    Text(L10n.zh("积累 2 日以上净值快照后自动绘制交互式资金曲线", en: "Interactive equity curve activates after 2+ daily snapshots"))
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, 12)
                .padding(.horizontal, 12)
                .background(Color.white.opacity(0.03), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                        .stroke(IOSTheme.hairline, lineWidth: 0.5)
                )
            }
        }
    }

    private func shortUSD(_ value: Double) -> String {
        let absVal = abs(value)
        let prefix = value < 0 ? "-$" : "$"
        if absVal >= 1_000_000 { return String(format: "%@%.2fM", prefix, absVal / 1_000_000) }
        if absVal >= 10_000 { return String(format: "%@%.1fk", prefix, absVal / 1_000) }
        return String(format: "%@%.0f", prefix, absVal)
    }
}

// MARK: - Interactive Daily PnL Bar Chart (Swift Charts)

struct IOSDailyPnlBarChart: View {
    let days: [IOSJournalCalendarDay]
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear

    @State private var selectedLabel: String?

    private var recentDays: [IOSJournalCalendarDay] {
        Array(days.suffix(14))
    }

    private var activeDay: IOSJournalCalendarDay? {
        guard let selectedLabel else { return nil }
        return recentDays.first { String($0.date.suffix(5)) == selectedLabel || $0.date == selectedLabel }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let day = activeDay {
                HStack(spacing: 8) {
                    Text(day.date)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                    Spacer()
                    Text(IOSTheme.formatUSD(day.pnlUsd, signed: true))
                        .font(IOSTheme.mono)
                        .foregroundStyle(day.pnlUsd >= 0 ? upColor : downColor)
                        .monospacedDigit()
                    Text("\(day.trades)\(L10n.zh("笔", en: "t")) · \(L10n.zh("胜", en: "W"))\(day.wins)")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(Color.white.opacity(0.06), in: Capsule())
            }

            if !recentDays.isEmpty {
                Chart(recentDays) { day in
                    let label = String(day.date.suffix(5))
                    let isSelected = activeDay?.date == day.date
                    BarMark(
                        x: .value("Date", label),
                        y: .value("PnL", day.pnlUsd)
                    )
                    .foregroundStyle((day.pnlUsd >= 0 ? upColor : downColor).opacity(activeDay == nil || isSelected ? 0.92 : 0.35))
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
                            .foregroundStyle(IOSTheme.hairline)
                        AxisValueLabel()
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .chartXSelection(value: $selectedLabel)
                .onChange(of: selectedLabel) { _, newVal in
                    if newVal != nil { IOSHaptics.selection() }
                }
                .frame(height: 132)
            }
        }
    }
}

// MARK: - 21-Day Interactive Quant PnL Calendar Heatmap

struct IOSPnlCalendarHeatmap: View {
    let days: [IOSJournalCalendarDay]
    var upColor: Color = IOSTheme.bull
    var downColor: Color = IOSTheme.bear
    var showHeader: Bool = true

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
            if showHeader || activeDay != nil {
                HStack(alignment: .firstTextBaseline) {
                    if showHeader {
                        Text(L10n.zh("近 21 日盈亏热力复盘", en: "21-Day PnL Heatmap"))
                            .font(IOSTheme.sectionTitle)
                            .foregroundStyle(IOSTheme.text)
                    }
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
                            Text("\(active.trades)\(L10n.zh("笔", en: "t"))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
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
                        if day.pnlUsd > 0 { return upColor.opacity(0.12 + intensity * 0.24) }
                        if day.pnlUsd < 0 { return downColor.opacity(0.12 + intensity * 0.24) }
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

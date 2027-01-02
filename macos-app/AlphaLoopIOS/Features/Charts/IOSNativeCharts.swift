import Charts
import SwiftUI

// MARK: - Apple Stocks Edge-to-Edge Interactive Equity Curve (CoreHaptics Scrub + Underline Range Tabs)

struct IOSInteractiveEquityChart: View {
    enum RangeOption: String, CaseIterable, Identifiable {
        case d7 = "1W"
        case d14 = "2W"
        case d30 = "1M"
        case all = "全部"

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
        VStack(alignment: .leading, spacing: 10) {
            if let pt = activePoint {
                HStack(spacing: 8) {
                    Text(pt.date)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Text(IOSTheme.formatUSD(equity(of: pt)))
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                        .monospacedDigit()
                    Text(IOSTheme.formatUSD(pt.dailyPnlUsd, signed: true))
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(pt.dailyPnlUsd >= 0 ? upColor : downColor)
                        .monospacedDigit()
                }
                .transition(.opacity)
            }

            if visiblePoints.count >= 2 {
                let vals = visiblePoints.map(equity(of:))
                let rawMin = vals.min() ?? 0
                let rawMax = vals.max() ?? 1
                let pad = max((rawMax - rawMin) * 0.12, max(abs(rawMax) * 0.002, 1.0))
                let minV = rawMin - pad
                let maxV = rawMax + pad
                let startEquity = vals.first ?? rawMin
                let endEquity = vals.last ?? rawMax
                let trendColor = endEquity >= startEquity ? upColor : downColor

                Chart(visiblePoints) { pt in
                    let val = equity(of: pt)

                    AreaMark(
                        x: .value("Date", pt.date),
                        yStart: .value("Base", minV),
                        yEnd: .value("Equity", val)
                    )
                    .interpolationMethod(.catmullRom)
                    .foregroundStyle(
                        LinearGradient(
                            colors: [trendColor.opacity(0.20), trendColor.opacity(0.0)],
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
                            .foregroundStyle(IOSTheme.textMuted.opacity(0.45))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
                        PointMark(
                            x: .value("Date", pt.date),
                            y: .value("Equity", val)
                        )
                        .symbolSize(48)
                        .foregroundStyle(IOSTheme.text)
                    }
                }
                .chartYScale(domain: minV...max(maxV, minV + 1))
                .chartXAxis(.hidden)
                .chartYAxis(.hidden)
                .chartXSelection(value: $selectedDate)
                .onChange(of: selectedDate) { _, newVal in
                    if newVal != nil {
                        IOSCoreHaptics.shared.chartScrubTick()
                    }
                }
                .frame(height: 132)

                if points.count >= 8 {
                    HStack(spacing: 20) {
                        ForEach(RangeOption.allCases) { option in
                            let active = range == option
                            Button {
                                IOSHaptics.selection()
                                withAnimation(.spring(response: 0.25, dampingFraction: 0.85)) {
                                    range = option
                                    selectedDate = nil
                                }
                            } label: {
                                VStack(spacing: 6) {
                                    Text(option.rawValue)
                                        .font(.system(size: 13, weight: active ? .semibold : .medium))
                                        .foregroundStyle(active ? IOSTheme.text : IOSTheme.textMuted)
                                    Rectangle()
                                        .fill(active ? IOSTheme.text : Color.clear)
                                        .frame(height: 2)
                                        .clipShape(Capsule())
                                }
                            }
                            .buttonStyle(.plain)
                        }
                        Spacer()
                    }
                }
            } else {
                Text(L10n.zh("积累 2 日以上净值快照后自动绘制资金曲线", en: "Equity curve activates after 2+ daily snapshots"))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
                    .padding(.vertical, 8)
            }
        }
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
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Text(IOSTheme.formatUSD(day.pnlUsd, signed: true))
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(day.pnlUsd >= 0 ? upColor : downColor)
                        .monospacedDigit()
                    Text("\(day.trades)\(L10n.zh("笔", en: "t")) · \(L10n.zh("胜", en: "W"))\(day.wins)")
                        .font(.system(size: 12))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }

            if !recentDays.isEmpty {
                Chart(recentDays) { day in
                    let label = String(day.date.suffix(5))
                    let isSelected = activeDay?.date == day.date
                    BarMark(
                        x: .value("Date", label),
                        y: .value("PnL", day.pnlUsd)
                    )
                    .foregroundStyle((day.pnlUsd >= 0 ? upColor : downColor).opacity(activeDay == nil || isSelected ? 0.92 : 0.32))
                    .cornerRadius(3)
                }
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                        AxisValueLabel()
                            .font(.system(size: 11))
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { _ in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5))
                            .foregroundStyle(IOSTheme.hairline)
                        AxisValueLabel()
                            .font(.system(size: 11))
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .chartXSelection(value: $selectedLabel)
                .onChange(of: selectedLabel) { _, newVal in
                    if newVal != nil { IOSCoreHaptics.shared.chartScrubTick() }
                }
                .frame(height: 128)
            }
        }
    }
}

// MARK: - 21-Day Interactive PnL Calendar Heatmap (Clean Flat Tiles, Zero Glow)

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
                        Text(L10n.zh("近 21 日盈亏复盘", en: "21-Day PnL"))
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                    }
                    Spacer()
                    if let active = activeDay {
                        HStack(spacing: 6) {
                            Text(String(active.date.suffix(5)))
                                .font(.system(size: 12))
                                .foregroundStyle(IOSTheme.textSecondary)
                            Text(IOSTheme.formatUSD(active.pnlUsd, signed: true))
                                .font(.system(size: 12, weight: .semibold))
                                .monospacedDigit()
                                .foregroundStyle(active.pnlUsd > 0 ? upColor : (active.pnlUsd < 0 ? downColor : IOSTheme.textSecondary))
                            Text("\(active.trades)\(L10n.zh("笔", en: "t"))")
                                .font(.system(size: 12))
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
                    let intensity = min(1.0, max(0.20, abs(day.pnlUsd) / maxAbsPnl))
                    let tileBg: Color = {
                        if day.pnlUsd > 0 { return upColor.opacity(0.10 + intensity * 0.22) }
                        if day.pnlUsd < 0 { return downColor.opacity(0.10 + intensity * 0.22) }
                        return IOSTheme.surface
                    }()
                    let tileFg: Color = day.pnlUsd > 0 ? upColor : (day.pnlUsd < 0 ? downColor : IOSTheme.textMuted)

                    Button {
                        IOSHaptics.selection()
                        selectedDate = day.date
                    } label: {
                        Text(shortPnl(day.pnlUsd))
                            .font(.system(size: 10, weight: .semibold))
                            .monospacedDigit()
                            .foregroundStyle(tileFg)
                            .lineLimit(1)
                            .minimumScaleFactor(0.65)
                            .frame(maxWidth: .infinity)
                            .frame(height: 36)
                            .background(tileBg, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .stroke(isSelected ? IOSTheme.text : Color.clear, lineWidth: isSelected ? 1.5 : 0)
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

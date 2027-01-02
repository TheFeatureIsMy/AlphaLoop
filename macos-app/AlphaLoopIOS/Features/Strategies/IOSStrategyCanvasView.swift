import SwiftUI

/// Native execution rail for one strategy.
/// Four words in reading order: feed, direction, risk, venue. No boxes, no status dots.
struct IOSStrategyCanvasView: View {
    let deployment: IOSDeploymentItem
    let isRunning: Bool
    let isRiskBlocked: Bool
    let activePositionsCount: Int

    private struct Stage {
        let title: String
        let detail: String
        let emphasis: Color
    }

    private var stages: [Stage] {
        let symbolLabel = deployment.symbols.first ?? L10n.zh("多标的", en: "Multi")
        let venue = deployment.brokerProvider.lowercased() == "paper" ? L10n.IOS.modePaper : deployment.brokerProvider
        let direction = Self.directionLabel(deployment.lastSignal, isRunning: isRunning)
        let riskDetail = isRiskBlocked
            ? L10n.zh("已锁定", en: "Locked")
            : String(format: "%.1f%%", deployment.riskPerTradePct ?? 1.0)
        let venueDetail = activePositionsCount > 0
            ? L10n.zh("\(activePositionsCount) 笔持仓", en: "\(activePositionsCount) open")
            : L10n.zh("\(deployment.totalOrders) 笔成交", en: "\(deployment.totalOrders) fills")
        return [
            Stage(title: L10n.zh("行情", en: "Feed"), detail: "\(symbolLabel) · \(deployment.timeframeLabel)", emphasis: IOSTheme.text),
            Stage(title: L10n.zh("方向", en: "Side"), detail: direction, emphasis: IOSTheme.text),
            Stage(
                title: L10n.zh("风控", en: "Risk"),
                detail: riskDetail,
                emphasis: isRiskBlocked ? IOSTheme.riskDanger : IOSTheme.text
            ),
            Stage(title: venue, detail: venueDetail, emphasis: IOSTheme.text),
        ]
    }

    private static func directionLabel(_ raw: String?, isRunning: Bool) -> String {
        switch raw?.lowercased() {
        case "long", "buy":
            return L10n.zh("做多", en: "Long")
        case "short", "sell":
            return L10n.zh("做空", en: "Short")
        case "flat", "neutral", "none", "":
            return isRunning ? L10n.zh("观望", en: "Flat") : L10n.zh("待机", en: "Idle")
        case .some(let other):
            return other.replacingOccurrences(of: "_", with: " ")
        case .none:
            return isRunning ? L10n.zh("观望", en: "Flat") : L10n.zh("待机", en: "Idle")
        }
    }

    var body: some View {
        Text(stages.map { "\($0.title) \($0.detail)" }.joined(separator: "   "))
            .font(.system(size: 15))
            .foregroundStyle(isRiskBlocked ? IOSTheme.riskDanger : IOSTheme.textSecondary)
            .lineLimit(2)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
    }
}

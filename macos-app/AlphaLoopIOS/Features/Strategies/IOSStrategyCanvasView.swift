import SwiftUI

/// Pure 120Hz Native SwiftUI `Canvas` Strategy Execution Pipeline Topology (Zero WKWebView).
/// Visualizes the live 4-stage quant pipeline:
/// Market Feed -> Signal Engine -> Risk Guard -> Execution Venue
struct IOSStrategyCanvasView: View {
    let deployment: IOSDeploymentItem
    let isRunning: Bool
    let isRiskBlocked: Bool
    let activePositionsCount: Int

    private struct StageNode {
        let title: String
        let detail: String
        let statusColor: Color
        let isActive: Bool
    }

    private var nodes: [StageNode] {
        let rawSymbol = deployment.symbols.first ?? "MULTI"
        let symbolLabel = rawSymbol.split(separator: "/").first.map(String.init) ?? rawSymbol
        let venue = deployment.brokerProvider.lowercased() == "paper" ? L10n.IOS.modePaper : deployment.brokerProvider.uppercased()
        let riskOK = !isRiskBlocked
        return [
            StageNode(
                title: L10n.zh("行情流", en: "Feed"),
                detail: "\(symbolLabel) · \(deployment.timeframeLabel)",
                statusColor: isRunning ? IOSTheme.bull : IOSTheme.textMuted,
                isActive: isRunning
            ),
            StageNode(
                title: L10n.zh("策略引擎", en: "Engine"),
                detail: deployment.lastSignal?.uppercased() ?? (isRunning ? L10n.zh("巡航", en: "SCAN") : L10n.zh("待机", en: "IDLE")),
                statusColor: isRunning ? IOSTheme.text : IOSTheme.textMuted,
                isActive: isRunning
            ),
            StageNode(
                title: L10n.zh("风控门禁", en: "Guard"),
                detail: riskOK
                    ? String(format: "%.1f%% R", deployment.riskPerTradePct ?? 1.0)
                    : L10n.zh("已锁定", en: "BLOCKED"),
                statusColor: riskOK ? IOSTheme.bull : IOSTheme.riskDanger,
                isActive: isRunning && riskOK
            ),
            StageNode(
                title: venue,
                detail: activePositionsCount > 0
                    ? L10n.zh("\(activePositionsCount) 持仓", en: "\(activePositionsCount) open")
                    : L10n.zh("\(deployment.totalOrders) 笔", en: "\(deployment.totalOrders) ord"),
                statusColor: activePositionsCount > 0 ? IOSTheme.bull : IOSTheme.textSecondary,
                isActive: isRunning && riskOK
            ),
        ]
    }

    var body: some View {
        let stageNodes = nodes
        let trackColor = IOSTheme.hairline
        let activeLineColor = (isRunning && !isRiskBlocked) ? IOSTheme.bull : IOSTheme.textMuted
        let nodeFill = IOSTheme.surface
        let textPrimary = IOSTheme.text
        let textSecondary = IOSTheme.textSecondary

        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(L10n.zh("执行拓扑", en: "Execution Pipeline"))
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text(isRunning ? L10n.zh("实时流", en: "Live") : L10n.zh("已暂停", en: "Paused"))
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(isRunning ? IOSTheme.bull : IOSTheme.textMuted)
            }

            Canvas { context, size in
                let count = stageNodes.count
                guard count >= 2 else { return }
                let padX: CGFloat = 12
                let nodeW: CGFloat = max(62, (size.width - padX * 2 - CGFloat(count - 1) * 14) / CGFloat(count))
                let nodeH: CGFloat = 58
                let yTop: CGFloat = (size.height - nodeH) / 2
                let midY = yTop + nodeH / 2
                let gap = (size.width - padX * 2 - nodeW * CGFloat(count)) / CGFloat(count - 1)

                // Connector lines + directional arrows
                for i in 0..<(count - 1) {
                    let x1 = padX + CGFloat(i) * (nodeW + gap) + nodeW
                    let x2 = x1 + gap
                    var line = Path()
                    line.move(to: CGPoint(x: x1, y: midY))
                    line.addLine(to: CGPoint(x: x2, y: midY))
                    context.stroke(
                        line,
                        with: .color(stageNodes[i].isActive ? activeLineColor.opacity(0.65) : trackColor),
                        style: StrokeStyle(lineWidth: 1.5, dash: stageNodes[i].isActive ? [] : [3, 3])
                    )

                    // Subtle arrowhead
                    var arrow = Path()
                    arrow.move(to: CGPoint(x: x2 - 4, y: midY - 3))
                    arrow.addLine(to: CGPoint(x: x2, y: midY))
                    arrow.addLine(to: CGPoint(x: x2 - 4, y: midY + 3))
                    context.stroke(
                        arrow,
                        with: .color(stageNodes[i].isActive ? activeLineColor.opacity(0.8) : trackColor),
                        style: StrokeStyle(lineWidth: 1.4, lineCap: .round, lineJoin: .round)
                    )
                }

                // Precision Stage Nodes
                for (i, node) in stageNodes.enumerated() {
                    let x = padX + CGFloat(i) * (nodeW + gap)
                    let rect = CGRect(x: x, y: yTop, width: nodeW, height: nodeH)
                    let rounded = Path(roundedRect: rect, cornerRadius: 12)
                    context.fill(rounded, with: .color(nodeFill))
                    context.stroke(rounded, with: .color(trackColor), lineWidth: 0.75)

                    // Status indicator dot
                    let dotRect = CGRect(x: x + 10, y: yTop + 12, width: 6, height: 6)
                    context.fill(Path(ellipseIn: dotRect), with: .color(node.statusColor))

                    // Title
                    let titleText = Text(node.title)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(textPrimary)
                    context.draw(titleText, at: CGPoint(x: x + 20, y: yTop + 15), anchor: .leading)

                    // Detail metric
                    let detailText = Text(node.detail)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(textSecondary)
                    context.draw(detailText, at: CGPoint(x: x + 10, y: yTop + 39), anchor: .leading)
                }
            }
            .frame(height: 82)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 12)
        .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
    }
}

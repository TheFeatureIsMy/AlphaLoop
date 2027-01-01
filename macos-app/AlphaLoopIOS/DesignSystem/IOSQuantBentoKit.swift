import SwiftUI

// MARK: - Bespoke Vector Asset Glyph (Replaces Plain Text Rows with Flagship Fintech Identity)

struct IOSAssetGlyph: View {
    let symbol: String
    var size: CGFloat = 36

    private var base: String {
        let upper = symbol.uppercased()
        if let slash = upper.firstIndex(of: "/") {
            return String(upper[..<slash])
        }
        if upper.hasSuffix("USDT") {
            return String(upper.dropLast(4))
        }
        if let dot = upper.firstIndex(of: ".") {
            return String(upper[..<dot])
        }
        return String(upper.prefix(4))
    }

    private var palette: (bg: Color, fg: Color, ring: Color) {
        switch base {
        case "BTC":
            return (Color(hex: "F7931A").opacity(0.14), Color(hex: "F7B24F"), Color(hex: "F7931A").opacity(0.32))
        case "ETH":
            return (Color(hex: "8DA2FB").opacity(0.14), Color(hex: "B4C3FF"), Color(hex: "8DA2FB").opacity(0.32))
        case "SOL":
            return (Color(hex: "38D9C0").opacity(0.14), Color(hex: "5EEAD4"), Color(hex: "38D9C0").opacity(0.32))
        case "LINK":
            return (Color(hex: "60A5FA").opacity(0.14), Color(hex: "93C5FD"), Color(hex: "60A5FA").opacity(0.32))
        case "AVAX":
            return (Color(hex: "FB7185").opacity(0.14), Color(hex: "FDA4AF"), Color(hex: "FB7185").opacity(0.32))
        case "SUI":
            return (Color(hex: "38BDF8").opacity(0.14), Color(hex: "7DD3FC"), Color(hex: "38BDF8").opacity(0.32))
        case "XRP":
            return (Color.white.opacity(0.08), Color(hex: "E2E8F0"), Color.white.opacity(0.18))
        case "DOGE":
            return (Color(hex: "EAB308").opacity(0.14), Color(hex: "FDE047"), Color(hex: "EAB308").opacity(0.32))
        default:
            return (IOSTheme.accent.opacity(0.14), IOSTheme.accent, IOSTheme.accent.opacity(0.30))
        }
    }

    var body: some View {
        let p = palette
        let radius = size * 0.31
        ZStack {
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .fill(p.bg)
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .stroke(p.ring, lineWidth: 0.75)
            glyphContent
                .foregroundStyle(p.fg)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private var glyphContent: some View {
        switch base {
        case "BTC":
            Image(systemName: "bitcoinsign")
                .font(.system(size: size * 0.44, weight: .bold))
        case "ETH":
            Image(systemName: "diamond.fill")
                .font(.system(size: size * 0.38, weight: .semibold))
        case "SOL":
            Image(systemName: "line.3.horizontal")
                .font(.system(size: size * 0.42, weight: .bold))
        case "LINK":
            Image(systemName: "hexagon")
                .font(.system(size: size * 0.44, weight: .bold))
        case "XRP":
            Image(systemName: "xmark")
                .font(.system(size: size * 0.40, weight: .bold))
        default:
            Text(String(base.prefix(2)))
                .font(.system(size: size * 0.34, weight: .bold, design: .monospaced))
        }
    }
}

// MARK: - Compact Nav Bar Channel Menu Pill (Replaces Bulky Top Strip)

struct IOSChannelNavPill: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    var body: some View {
        Menu {
            ForEach(IOSAccountMode.allCases) { item in
                Button {
                    guard item != mode else { return }
                    onSelect(item)
                } label: {
                    Label {
                        Text("\(item.shortLabel) · \(item.codeLabel)")
                    } icon: {
                        Image(systemName: item == mode ? "checkmark.circle.fill" : (item == .live ? "bolt.shield" : "flask"))
                    }
                }
            }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(mode.accentColor)
                    .frame(width: 6, height: 6)
                Text(mode.shortLabel)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(mode.accentColor)
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(mode.accentColor.opacity(0.8))
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(mode.accentColor.opacity(0.14), in: Capsule())
            .overlay(Capsule().stroke(mode.accentColor.opacity(0.38), lineWidth: 0.75))
        }
        .accessibilityLabel(mode.displayName)
    }
}

// MARK: - Swiss Chronograph Readiness Arc Gauge (270° Segmented Arc)

struct IOSReadinessArcGauge: View {
    let score: Int
    let subtitle: String
    let accent: Color
    var size: CGFloat = 86

    private var ratio: CGFloat {
        CGFloat(min(100, max(0, score))) / 100.0
    }

    var body: some View {
        ZStack {
            Circle()
                .trim(from: 0, to: 0.78)
                .stroke(Color.white.opacity(0.09), style: StrokeStyle(lineWidth: 6.5, lineCap: .round))
                .rotationEffect(.degrees(130))

            Circle()
                .trim(from: 0, to: 0.78 * ratio)
                .stroke(accent, style: StrokeStyle(lineWidth: 6.5, lineCap: .round))
                .rotationEffect(.degrees(130))
                .animation(.spring(response: 0.5, dampingFraction: 0.82), value: score)

            VStack(spacing: 2) {
                Text("\(score)")
                    .font(.system(size: size * 0.25, weight: .bold, design: .monospaced))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
                Text(subtitle)
                    .font(.system(size: 9, weight: .medium, design: .monospaced))
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(1)
            }
        }
        .frame(width: size, height: size)
    }
}

// MARK: - Lightweight Smooth Micro Sparkline (Canvas — Zero Overhead in Bento & Bot Cards)

struct IOSMicroSparkline: View {
    let values: [Double]
    let color: Color
    var height: CGFloat = 34

    var body: some View {
        Canvas { context, size in
            guard values.count >= 2, size.width > 4, size.height > 4 else { return }
            let minV = values.min() ?? 0
            let maxV = values.max() ?? 1
            let span = max(maxV - minV, 1e-6)
            let pad: CGFloat = 2

            let pts: [CGPoint] = values.enumerated().map { idx, v in
                let x = pad + CGFloat(idx) / CGFloat(values.count - 1) * (size.width - pad * 2)
                let y = size.height - pad - CGFloat((v - minV) / span) * (size.height - pad * 2)
                return CGPoint(x: x, y: y)
            }

            var line = Path()
            line.move(to: pts[0])
            for i in 0..<(pts.count - 1) {
                let mid = CGPoint(x: (pts[i].x + pts[i + 1].x) * 0.5, y: (pts[i].y + pts[i + 1].y) * 0.5)
                line.addQuadCurve(to: mid, control: pts[i])
            }
            if let last = pts.last {
                line.addLine(to: last)
            }

            var area = line
            if let last = pts.last, let first = pts.first {
                area.addLine(to: CGPoint(x: last.x, y: size.height))
                area.addLine(to: CGPoint(x: first.x, y: size.height))
                area.closeSubpath()
            }

            context.fill(
                area,
                with: .linearGradient(
                    Gradient(colors: [color.opacity(0.24), color.opacity(0.0)]),
                    startPoint: CGPoint(x: 0, y: 0),
                    endPoint: CGPoint(x: 0, y: size.height)
                )
            )
            context.stroke(line, with: .color(color), style: StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
        }
        .frame(height: height)
        .accessibilityHidden(true)
    }
}

// MARK: - Apple Wallet / Stocks Bento Metric Tile

struct IOSBentoTile<Content: View>: View {
    let icon: String
    let iconColor: Color
    let title: String
    var trailing: String? = nil
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            HStack(spacing: 6) {
                Image(systemName: icon)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(iconColor)
                    .frame(width: 22, height: 22)
                    .background(iconColor.opacity(0.14), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                Text(title)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(1)
                Spacer(minLength: 2)
                if let trailing {
                    Text(trailing)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(IOSSpacing.sm)
        .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
                .stroke(IOSTheme.hairline, lineWidth: 0.5)
        )
    }
}

// MARK: - Guard Utilization Sleek Capsule Bar (Replaces Raw SwiftUI ProgressView)

struct IOSGuardBarRow: View {
    let title: String
    let status: String
    let statusColor: Color
    let progress: Double
    let currentText: String
    let limitText: String
    var reasons: [String] = []

    private var clamped: Double { min(1.0, max(0.0, progress)) }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: IOSSpacing.xs) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 6, height: 6)
                Text(title)
                    .font(IOSTheme.bodyStrong)
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(currentText) / \(limitText)")
                    .font(IOSTheme.monoLabel)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(Color.white.opacity(0.08))
                    Capsule()
                        .fill(
                            LinearGradient(
                                colors: [statusColor.opacity(0.75), statusColor],
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                        )
                        .frame(width: max(6, geo.size.width * clamped))
                }
            }
            .frame(height: 6)

            if !reasons.isEmpty {
                Text(reasons.joined(separator: " · "))
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
    }
}

// MARK: - Risk / Reward Visual Proportion Bar (For AI Signal Approval Cards)

struct IOSRiskRewardBar: View {
    let entry: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let upColor: Color

    private var ratios: (riskPct: CGFloat, rr: Double)? {
        guard let sl = stopLoss, let tp = takeProfit, sl > 0, tp > 0 else { return nil }
        let risk = abs(entry - sl)
        let reward = abs(tp - entry)
        guard risk > 0, reward > 0 else { return nil }
        let rawRisk = risk / (risk + reward)
        return (CGFloat(min(0.48, max(0.16, rawRisk))), reward / risk)
    }

    var body: some View {
        if let r = ratios {
            VStack(spacing: 4) {
                HStack {
                    Text(L10n.zh("盈亏比结构", en: "Risk / Reward"))
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                    Spacer()
                    Text(String(format: "R:R %.2f×", r.rr))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.text)
                }
                GeometryReader { geo in
                    HStack(spacing: 1.5) {
                        Capsule()
                            .fill(IOSTheme.riskDanger.opacity(0.78))
                            .frame(width: max(12, geo.size.width * r.riskPct))
                        Capsule()
                            .fill(upColor.opacity(0.86))
                    }
                }
                .frame(height: 5)
            }
        }
    }
}

// MARK: - Native Apple iOS Settings Icon Tile

struct IOSSettingsIconTile: View {
    let systemImage: String
    let tint: Color

    var body: some View {
        Image(systemName: systemImage)
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(Color.white)
            .frame(width: 30, height: 30)
            .background(
                LinearGradient(
                    colors: [tint, tint.opacity(0.78)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                in: RoundedRectangle(cornerRadius: 8, style: .continuous)
            )
    }
}

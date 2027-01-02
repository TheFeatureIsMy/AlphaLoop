import SwiftUI

// MARK: - Clean Achromatic Circular Asset Monogram (Apple Wallet / Robinhood Style)

struct IOSAssetGlyph: View {
    let symbol: String
    var size: CGFloat = 36

    private var base: String {
        let upper = symbol.uppercased()
        if let slash = upper.firstIndex(of: "/") { return String(upper[..<slash]) }
        if upper.hasSuffix("USDT") { return String(upper.dropLast(4)) }
        if let dot = upper.firstIndex(of: ".") { return String(upper[..<dot]) }
        return String(upper.prefix(4))
    }

    var body: some View {
        ZStack {
            Circle()
                .fill(IOSTheme.surface)
            glyphContent
                .foregroundStyle(IOSTheme.text)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private var glyphContent: some View {
        switch base {
        case "BTC":
            Image(systemName: "bitcoinsign")
                .font(.system(size: size * 0.42, weight: .bold))
        case "ETH":
            Image(systemName: "diamond.fill")
                .font(.system(size: size * 0.36, weight: .semibold))
        case "SOL":
            Image(systemName: "line.3.horizontal")
                .font(.system(size: size * 0.40, weight: .bold))
        case "LINK":
            Image(systemName: "hexagon")
                .font(.system(size: size * 0.40, weight: .bold))
        default:
            Text(String(base.prefix(2)))
                .font(.system(size: size * 0.33, weight: .bold))
        }
    }
}

// MARK: - Restrained Native Nav Bar Channel Switcher (Zero Double-Pill on iOS 26)

struct IOSChannelNavPill: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    private var dotColor: Color {
        mode == .live ? IOSTheme.warning : IOSTheme.textSecondary
    }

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
            HStack(spacing: 5) {
                Circle()
                    .fill(dotColor)
                    .frame(width: 6, height: 6)
                Text(mode.shortLabel)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(mode == .live ? IOSTheme.warning : IOSTheme.text)
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            .padding(.horizontal, 4)
            .padding(.vertical, 3)
            .contentShape(Capsule())
        }
        .accessibilityLabel(mode.displayName)
    }
}

// MARK: - Slim Hairline Guard Water-Level Row (Apple Health / Screen Time Clarity)

struct IOSGuardBarRow: View {
    let title: String
    let statusColor: Color
    let progress: Double
    let currentText: String
    let limitText: String
    var isWarningOrDanger: Bool = false
    var reasons: [String] = []

    private var clamped: Double { min(1.0, max(0.0, progress)) }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .firstTextBaseline) {
                Text(title)
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(currentText) / \(limitText)")
                    .font(.system(size: 13, weight: isWarningOrDanger ? .semibold : .medium))
                    .monospacedDigit()
                    .foregroundStyle(isWarningOrDanger ? statusColor : IOSTheme.textSecondary)
            }

            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(IOSTheme.surfaceElevated)
                    Capsule()
                        .fill(isWarningOrDanger ? statusColor : IOSTheme.textSecondary)
                        .frame(width: max(4, geo.size.width * clamped))
                }
            }
            .frame(height: 3.5)

            if !reasons.isEmpty {
                Text(reasons.map { IOSTheme.localizedReasonCode($0) }.joined(separator: " · "))
                    .font(.system(size: 12))
                    .foregroundStyle(isWarningOrDanger ? statusColor : IOSTheme.textMuted)
            }
        }
    }
}

// MARK: - Risk / Reward Visual Proportion Bar (Ultra-Slim 3.5pt Track)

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
            VStack(spacing: 5) {
                HStack {
                    Text(L10n.zh("预期盈亏比", en: "Risk / Reward"))
                        .font(.system(size: 12, weight: .regular))
                        .foregroundStyle(IOSTheme.textSecondary)
                    Spacer()
                    Text(String(format: "%.2f×", r.rr))
                        .font(.system(size: 13, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(upColor)
                }
                GeometryReader { geo in
                    HStack(spacing: 2) {
                        Capsule()
                            .fill(IOSTheme.riskDanger.opacity(0.82))
                            .frame(width: max(12, geo.size.width * r.riskPct))
                        Capsule()
                            .fill(upColor.opacity(0.88))
                    }
                }
                .frame(height: 3.5)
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
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Color.white)
            .frame(width: 28, height: 28)
            .background(tint, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
    }
}

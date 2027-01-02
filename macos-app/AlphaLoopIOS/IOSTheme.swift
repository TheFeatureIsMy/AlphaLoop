import SwiftUI

enum IOSSpacing {
    static let xxs: CGFloat = 4
    static let xs: CGFloat = 8
    static let sm: CGFloat = 12
    static let md: CGFloat = 16
    static let lg: CGFloat = 20
    static let xl: CGFloat = 24
    static let xxl: CGFloat = 32
}

enum IOSRadius {
    static let sm: CGFloat = 8
    static let md: CGFloat = 14
    static let lg: CGFloat = 18
}

enum IOSTheme {
    // Swiss Quant Obsidian Matte Canvas
    static let background = Color(hex: "060709")
    static let card = Color(hex: "101217")
    static let surface = Color(hex: "161921")
    static let surfaceElevated = Color(hex: "1C202A")
    static let border = Color.white.opacity(0.13)
    static let hairline = Color.white.opacity(0.08)

    // Brand & Channel Accents (Paper = Cyan-Mint, Live = Obsidian Amber)
    static let paperAccent = Color(hex: "38D9C0")
    static let accent = Color(hex: "E5A93C")
    static let onAccent = Color(hex: "07090C")
    static let platinum = Color(hex: "F5F6F8")

    static let text = Color(hex: "F5F6F8")
    static let textSecondary = Color(hex: "8E96A4")
    static let textMuted = Color(hex: "5D6573")

    // Semantic Price & Invariant Risk Colors
    static let bull = Color(hex: "1AD395")
    static let bear = Color(hex: "F4586E")
    static let warning = Color(hex: "E5A93C")
    static let info = Color(hex: "60A5FA")

    static let riskSafe = bull
    static let riskDanger = bear

    // Integer point-size SF font tokens (Apple HIG scale, tabular digits)
    static let heroNumber = Font.system(size: 34, weight: .bold, design: .monospaced)
    static let title = Font.system(size: 26, weight: .bold)
    static let cardTitle = Font.system(size: 16, weight: .semibold)
    static let sectionTitle = Font.system(size: 14, weight: .semibold)
    static let bodyText = Font.system(size: 14, weight: .regular)
    static let bodyStrong = Font.system(size: 14, weight: .semibold)
    static let captionText = Font.system(size: 12, weight: .regular)
    static let monoLabel = Font.system(size: 11, weight: .medium, design: .monospaced)
    static let mono = Font.system(size: 12, weight: .medium, design: .monospaced)
    static let monoMetric = Font.system(size: 15, weight: .semibold, design: .monospaced)
    static let badge = Font.system(size: 11, weight: .semibold, design: .monospaced)

    static func gainColor(_ value: Double, convention: IOSPriceColorConvention) -> Color {
        if value == 0 { return textSecondary }
        switch convention {
        case .greenUp:
            return value > 0 ? bull : bear
        case .redUp:
            return value > 0 ? bear : bull
        }
    }

    static func backgroundView(modeAccent: Color = accent) -> some View {
        IOSMatteBackdrop(modeAccent: modeAccent)
    }

    static var backgroundView: some View {
        backgroundView(modeAccent: accent)
    }

    static func formatUSD(_ value: Double, signed: Bool = false) -> String {
        let absVal = abs(value)
        let prefix: String
        if signed {
            prefix = value > 0 ? "+$" : (value < 0 ? "-$" : "$")
        } else {
            prefix = value < 0 ? "-$" : "$"
        }
        if absVal >= 1_000_000 {
            return String(format: "%@%.2fM", prefix, absVal / 1_000_000)
        }
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 2
        let numStr = formatter.string(from: NSNumber(value: absVal)) ?? String(format: "%.2f", absVal)
        return "\(prefix)\(numStr)"
    }

    static func formatPct(_ value: Double, signed: Bool = true) -> String {
        if signed {
            return String(format: "%+.2f%%", value)
        }
        return String(format: "%.2f%%", value)
    }

    static func formatPrice(_ value: Double) -> String {
        if value >= 1000 {
            return value.formatted(.number.grouping(.automatic).precision(.fractionLength(2)))
        }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }

    static func localizedRiskState(_ state: String) -> String {
        switch state.lowercased() {
        case "normal", "healthy", "ok", "safe":
            return L10n.zh("风控正常", en: "NORMAL")
        case "restricted", "blocked", "warning", "watch", "degraded":
            return L10n.zh("限制开仓", en: "RESTRICTED")
        case "emergency_locked", "locked", "halted", "danger":
            return L10n.zh("紧急锁定", en: "LOCKED")
        default:
            return state.uppercased()
        }
    }
}

struct IOSCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        content.modifier(IOSMatteCardModifier(accentBorder: accentBorder, cornerRadius: IOSRadius.lg, padding: padding))
    }
}

extension View {
    func iosCard(accentBorder: Color? = nil, padding: CGFloat = IOSSpacing.md) -> some View {
        modifier(IOSCardModifier(accentBorder: accentBorder, padding: padding))
    }

    func iosFrostedSurface(
        cornerRadius: CGFloat = IOSRadius.lg,
        accentBorder: Color? = nil,
        padding: CGFloat = IOSSpacing.md
    ) -> some View {
        modifier(IOSFrostedChromeModifier(cornerRadius: cornerRadius, accentBorder: accentBorder, padding: padding))
    }

    func iosGlassNavigationChrome() -> some View {
        modifier(IOSGlassNavigationChromeModifier())
    }

    func iosFrostedSheet() -> some View {
        modifier(IOSFrostedSheetModifier())
    }

    func iosPageBackground() -> some View {
        self
            .scrollContentBackground(.hidden)
            .background(IOSTheme.background)
    }
}

struct IOSSectionLabel: View {
    let text: String
    var body: some View {
        Text(text)
            .font(IOSTheme.sectionTitle)
            .foregroundStyle(IOSTheme.text)
    }
}

struct IOSHairlineDivider: View {
    var body: some View {
        Rectangle()
            .fill(IOSTheme.hairline)
            .frame(height: 0.5)
    }
}

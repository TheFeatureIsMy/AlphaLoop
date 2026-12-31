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
    static let md: CGFloat = 12
    static let lg: CGFloat = 16
}

enum IOSTheme {
    static let background = Color(hex: "000000")
    static let card = Color(hex: "111318")
    static let surface = Color(hex: "171A21")
    static let surfaceElevated = Color(hex: "1F232C")
    static let border = Color(hex: "262B36")
    static let hairline = Color(hex: "1E232D")

    static let accent = Color(hex: "E5A93C")
    static let onAccent = Color(hex: "090B0E")
    static let platinum = Color(hex: "F2F4F7")

    static let text = Color(hex: "F2F4F7")
    static let textSecondary = Color(hex: "8E95A2")
    static let textMuted = Color(hex: "5E6573")

    static let bull = Color(hex: "16C784")
    static let bear = Color(hex: "EA3943")
    static let warning = Color(hex: "F59E0B")
    static let info = Color(hex: "60A5FA")

    static let riskSafe = bull
    static let riskDanger = bear

    // Integer point-size SF font tokens (Apple HIG scale, no half points)
    static let heroNumber = Font.system(size: 34, weight: .bold, design: .rounded)
    static let title = Font.system(size: 28, weight: .bold)
    static let cardTitle = Font.system(size: 17, weight: .semibold)
    static let sectionTitle = Font.system(size: 15, weight: .semibold)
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
        if value >= 1000 { return String(format: "%.2f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }
}

struct IOSCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        content.modifier(IOSMatteCardModifier(accentBorder: accentBorder, cornerRadius: IOSRadius.md, padding: padding))
    }
}

extension View {
    func iosCard(accentBorder: Color? = nil, padding: CGFloat = IOSSpacing.md) -> some View {
        modifier(IOSCardModifier(accentBorder: accentBorder, padding: padding))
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
            .foregroundStyle(IOSTheme.textSecondary)
    }
}

struct IOSHairlineDivider: View {
    var body: some View {
        Rectangle()
            .fill(IOSTheme.hairline)
            .frame(height: 0.5)
    }
}

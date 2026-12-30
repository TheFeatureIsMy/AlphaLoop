import SwiftUI

/// Refined OLED Obsidian design tokens — restrained, high-contrast institutional mobile typography.
enum IOSTheme {
    static let background = Color(hex: "000000")
    static let card = Color(hex: "111318")
    static let surface = Color(hex: "171A21")
    static let surfaceElevated = Color(hex: "1F232C")
    static let border = Color.white.opacity(0.08)
    static let hairline = Color.white.opacity(0.07)

    static let accent = Color(hex: "E5A93C")
    static let onAccent = Color(hex: "090B0E")
    static let platinum = Color(hex: "F8FAFC")
    static let text = Color(hex: "F2F4F7")
    static let textSecondary = Color(hex: "8E95A2")
    static let textMuted = Color(hex: "5E6573")

    static let bull = Color(hex: "16C784")
    static let bear = Color(hex: "EA3943")
    static let warning = Color(hex: "F59E0B")
    static let info = Color(hex: "60A5FA")

    // Restrained SF Pro hierarchy (SF Mono strictly for tabular tickers & prices)
    static let heroNumber = Font.system(size: 36, weight: .bold, design: .rounded)
    static let title = Font.system(size: 28, weight: .bold)
    static let sectionTitle = Font.system(size: 15, weight: .semibold)
    static let bodyText = Font.system(size: 14, weight: .regular)
    static let captionText = Font.system(size: 12, weight: .regular)
    static let monoLabel = Font.system(size: 11, weight: .medium, design: .monospaced)
    static let mono = Font.system(size: 12.5, weight: .medium, design: .monospaced)
    static let monoMetric = Font.system(size: 15, weight: .semibold, design: .monospaced)

    static func backgroundView(modeAccent: Color = accent) -> some View {
        IOSLiquidGlassBackdrop(modeAccent: modeAccent)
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
    var padding: CGFloat = 16

    func body(content: Content) -> some View {
        content
            .modifier(IOSMatteCardModifier(accentBorder: accentBorder, cornerRadius: 16, padding: padding))
    }
}

extension View {
    func iosCard(accentBorder: Color? = nil, padding: CGFloat = 16) -> some View {
        modifier(IOSCardModifier(accentBorder: accentBorder, padding: padding))
    }

    func iosPageBackground() -> some View {
        self
            .scrollContentBackground(.hidden)
            .background(IOSTheme.background)
    }
}

/// Clean section header — no noisy ALL-CAPS English eyebrows.
struct IOSSectionLabel: View {
    let text: String
    var body: some View {
        Text(text)
            .font(.system(size: 13, weight: .semibold))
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

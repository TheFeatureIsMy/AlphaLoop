import SwiftUI

/// Obsidian & Tungsten Amber mobile design system aligned with AlphaLoop V3.
enum IOSTheme {
    static let background = Color(hex: "07090D")
    static let card = Color(hex: "0F1218")
    static let surface = Color(hex: "141821")
    static let surfaceElevated = Color(hex: "1B202C")
    static let border = Color.white.opacity(0.08)
    static let accent = Color(hex: "E5A93C")
    static let onAccent = Color(hex: "08090C")
    static let platinum = Color(hex: "F8FAFC")
    static let text = Color(hex: "EEF0F3")
    static let textSecondary = Color(hex: "949BA6")
    static let textMuted = Color(hex: "6B7280")
    static let bull = Color(hex: "14C878")
    static let bear = Color(hex: "EF455A")
    static let warning = Color(hex: "F59E0B")
    static let info = Color(hex: "60A5FA")

    // Typography — SF Pro for readable prose, SF Mono for tickers/prices/metrics
    static let monoLabel = Font.system(size: 10, weight: .semibold, design: .monospaced)
    static let mono = Font.system(size: 12, weight: .medium, design: .monospaced)
    static let monoMetric = Font.system(size: 15, weight: .bold, design: .monospaced)
    static let heroNumber = Font.system(size: 34, weight: .bold, design: .rounded)
    static let title = Font.system(size: 26, weight: .bold, design: .rounded)
    static let sectionTitle = Font.system(size: 15, weight: .semibold)
    static let bodyText = Font.system(size: 14, weight: .regular)
    static let captionText = Font.system(size: 12, weight: .regular)

    static func backgroundView(modeAccent: Color = accent) -> some View {
        ZStack {
            background.ignoresSafeArea()
            RadialGradient(
                colors: [modeAccent.opacity(0.08), .clear],
                center: .top,
                startRadius: 10,
                endRadius: 380
            )
            .ignoresSafeArea()
        }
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
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(IOSTheme.card)
            .overlay(
                RoundedRectangle(cornerRadius: 14)
                    .stroke(accentBorder ?? IOSTheme.border, lineWidth: 1)
            )
            .clipShape(RoundedRectangle(cornerRadius: 14))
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

struct IOSSectionLabel: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(IOSTheme.monoLabel)
            .tracking(1.1)
            .foregroundStyle(IOSTheme.textMuted)
    }
}

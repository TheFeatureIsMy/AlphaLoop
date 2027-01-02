import SwiftUI
import UIKit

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
    static let sm: CGFloat = 10
    static let md: CGFloat = 14
    static let lg: CGFloat = 18
}

/// Adaptive Swiss-Instrument Finance Design Tokens (Apple Stocks × Robinhood × Revolut).
/// - Pure achromatic surfaces (OLED Black #000000 in Dark; Crisp White #FFFFFF in Light)
/// - Pure monochrome primary CTA (White fill in Dark; Black fill in Light)
/// - Semantic colors strictly reserved for real financial PnL, direction, SL/TP, and risk states
/// - SF Pro Display + `.monospacedDigit()` everywhere (zero typewriter SF Mono costume)
enum IOSTheme {
    private static func dynamic(dark: UInt32, light: UInt32) -> Color {
        Color(uiColor: UIColor { traits in
            let hex = traits.userInterfaceStyle == .dark ? dark : light
            let r = CGFloat((hex >> 16) & 0xFF) / 255.0
            let g = CGFloat((hex >> 8) & 0xFF) / 255.0
            let b = CGFloat(hex & 0xFF) / 255.0
            return UIColor(red: r, green: g, blue: b, alpha: 1.0)
        })
    }

    private static func dynamicAlpha(darkWhite: CGFloat, darkAlpha: CGFloat, lightWhite: CGFloat, lightAlpha: CGFloat) -> Color {
        Color(uiColor: UIColor { traits in
            if traits.userInterfaceStyle == .dark {
                return UIColor(white: darkWhite, alpha: darkAlpha)
            }
            return UIColor(white: lightWhite, alpha: lightAlpha)
        })
    }

    // MARK: - Achromatic Adaptive Surfaces (Zero Tinted Fog, Zero Glowing Outlines)

    static let background = dynamic(dark: 0x000000, light: 0xFFFFFF)
    static let card = dynamic(dark: 0x141416, light: 0xF5F5F7)
    static let surface = dynamic(dark: 0x1C1C1F, light: 0xEFEFF4)
    static let surfaceElevated = dynamic(dark: 0x26262A, light: 0xE5E5EA)

    static let hairline = dynamicAlpha(darkWhite: 1.0, darkAlpha: 0.09, lightWhite: 0.0, lightAlpha: 0.08)
    static let border = dynamicAlpha(darkWhite: 1.0, darkAlpha: 0.14, lightWhite: 0.0, lightAlpha: 0.12)

    // MARK: - Monochrome Brand & Primary Action Hierarchy

    static let primaryActionBg = dynamic(dark: 0xFFFFFF, light: 0x000000)
    static let primaryActionFg = dynamic(dark: 0x000000, light: 0xFFFFFF)

    /// Restrained channel indicators (paper = clean monochrome primary; live = refined Apple Amber)
    static let paperAccent = primaryActionBg
    static let accent = dynamic(dark: 0xFF9F0A, light: 0xC96A00)
    static let onAccent = primaryActionFg
    static let platinum = primaryActionBg

    // MARK: - Text Hierarchy (Apple HIG Contrast Ratios)

    static let text = dynamic(dark: 0xF5F5F7, light: 0x000000)
    static let textSecondary = dynamic(dark: 0x8E8E93, light: 0x6E6E73)
    static let textMuted = dynamic(dark: 0x636366, light: 0x8E8E93)

    // MARK: - Strict Semantic Colors (Used ONLY for Financial Direction & Risk Safety)

    static let bull = dynamic(dark: 0x30D158, light: 0x248A3D)
    static let bear = dynamic(dark: 0xFF453A, light: 0xD70015)
    static let warning = dynamic(dark: 0xFF9F0A, light: 0xC96A00)
    static let info = dynamic(dark: 0x0A84FF, light: 0x007AFF)

    static let riskSafe = bull
    static let riskDanger = bear

    // MARK: - SF Pro Typography Scale (Tabular Numerals via .monospacedDigit(), NO Typewriter Mono Costume)

    static let heroNumber = Font.system(size: 38, weight: .bold, design: .default)
    static let title = Font.system(size: 26, weight: .bold, design: .default)
    static let cardTitle = Font.system(size: 16, weight: .semibold, design: .default)
    static let sectionTitle = Font.system(size: 17, weight: .bold, design: .default)
    static let bodyText = Font.system(size: 15, weight: .regular, design: .default)
    static let bodyStrong = Font.system(size: 15, weight: .semibold, design: .default)
    static let captionText = Font.system(size: 13, weight: .regular, design: .default)
    static let monoLabel = Font.system(size: 12, weight: .medium, design: .default)
    static let mono = Font.system(size: 13, weight: .medium, design: .default)
    static let monoMetric = Font.system(size: 15, weight: .semibold, design: .default)
    static let badge = Font.system(size: 11, weight: .semibold, design: .default)
    static let codeMono = Font.system(size: 12, weight: .medium, design: .monospaced)

    static func gainColor(_ value: Double, convention: IOSPriceColorConvention) -> Color {
        if value == 0 { return textSecondary }
        switch convention {
        case .greenUp:
            return value > 0 ? bull : bear
        case .redUp:
            return value > 0 ? bear : bull
        }
    }

    static func backgroundView(modeAccent: Color = primaryActionBg) -> some View {
        background.ignoresSafeArea()
    }

    static var backgroundView: some View {
        background.ignoresSafeArea()
    }

    // MARK: - Precision Financial Formatting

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
        let numStr = absVal.formatted(.number.grouping(.automatic).precision(.fractionLength(2)))
        return "\(prefix)\(numStr)"
    }

    static func formatCompactUSD(_ value: Double, signed: Bool = false) -> String {
        let absVal = abs(value)
        let prefix = signed ? (value > 0 ? "+$" : (value < 0 ? "-$" : "$")) : (value < 0 ? "-$" : "$")
        if absVal >= 1_000_000 { return String(format: "%@%.2fM", prefix, absVal / 1_000_000) }
        if absVal >= 10_000 {
            let numStr = absVal.formatted(.number.grouping(.automatic).precision(.fractionLength(0)))
            return "\(prefix)\(numStr)"
        }
        return formatUSD(value, signed: signed)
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
            return L10n.zh("风控正常", en: "Normal")
        case "restricted", "blocked", "warning", "watch", "degraded":
            return L10n.zh("限制开仓", en: "Restricted")
        case "emergency_locked", "locked", "halted", "danger":
            return L10n.zh("紧急锁定", en: "Locked")
        default:
            return state.uppercased()
        }
    }

    static func localizedReasonCode(_ code: String) -> String {
        switch code.lowercased() {
        case "correlation_elevated":
            return L10n.zh("相关性敞口偏高，建议控制同向仓位", en: "Elevated portfolio correlation")
        case "manual_block":
            return L10n.zh("已手动暂停新开仓", en: "Manual entry pause active")
        case "emergency_stop", "manual_emergency_stop":
            return L10n.zh("全局紧急熔断已生效", en: "Global emergency stop active")
        case "daily_loss_near_limit":
            return L10n.zh("接近单日亏损上限", en: "Approaching daily loss limit")
        case "drawdown_warning":
            return L10n.zh("组合回撤触发警戒", en: "Portfolio drawdown warning")
        default:
            return code.replacingOccurrences(of: "_", with: " ")
        }
    }

    static func formatGuardMetric(key: String, value: Double) -> String {
        let lower = key.lowercased()
        if lower.contains("consecutive") || lower.contains("count") || lower.contains("loss_streak") {
            return String(format: "%.0f", value)
        }
        if lower.contains("correlation") || lower.contains("ratio") {
            let pct = value <= 1.0 ? value * 100.0 : value
            return String(format: "%.0f%%", pct)
        }
        if lower.contains("loss") || lower.contains("drawdown") || lower.contains("pct") {
            return String(format: "%.1f%%", value)
        }
        if abs(value) >= 100 { return String(format: "%.0f", value) }
        if abs(value) >= 1 { return String(format: "%.1f", value) }
        return String(format: "%.2f", value)
    }
}

// MARK: - Split-Decimal Apple Wallet / Robinhood Hero Currency Display

struct IOSSplitCurrencyText: View {
    let value: Double
    var signed: Bool = false
    var color: Color = IOSTheme.text
    var integerSize: CGFloat = 38
    var decimalSize: CGFloat = 25

    private var parts: (prefix: String, integer: String, fraction: String) {
        let absVal = abs(value)
        let prefix: String
        if signed {
            prefix = value > 0 ? "+$" : (value < 0 ? "-$" : "$")
        } else {
            prefix = value < 0 ? "-$" : "$"
        }
        let formatted = absVal.formatted(.number.grouping(.automatic).precision(.fractionLength(2)))
        if let dot = formatted.lastIndex(of: ".") {
            return (prefix, String(formatted[..<dot]), String(formatted[dot...]))
        }
        return (prefix, formatted, "")
    }

    var body: some View {
        let p = parts
        HStack(alignment: .firstTextBaseline, spacing: 0) {
            Text(p.prefix)
                .font(.system(size: decimalSize + 2, weight: .semibold))
                .foregroundStyle(color.opacity(0.76))
            Text(p.integer)
                .font(.system(size: integerSize, weight: .bold))
                .tracking(-1.2)
                .foregroundStyle(color)
            if !p.fraction.isEmpty {
                Text(p.fraction)
                    .font(.system(size: decimalSize, weight: .semibold))
                    .foregroundStyle(color.opacity(0.46))
            }
        }
        .monospacedDigit()
        .contentTransition(.numericText(value: value))
    }
}

// MARK: - Clean Surface Modifiers (Elevation Replaces Colored Borders)

struct IOSCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
        content
            .padding(padding)
            .background(IOSTheme.card, in: shape)
            .overlay {
                if let accentBorder {
                    shape.stroke(accentBorder.opacity(0.45), lineWidth: 1)
                }
            }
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
            .tracking(-0.3)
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

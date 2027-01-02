import SwiftUI

// MARK: - Subtle Semantic Tag (Minimal, Non-Neon)

struct IOSBadge: View {
    let text: String
    var color: Color = IOSTheme.textSecondary

    var body: some View {
        Text(text)
            .font(IOSTheme.badge)
            .monospacedDigit()
            .foregroundStyle(color)
            .lineLimit(1)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(color.opacity(0.12), in: Capsule())
    }
}

typealias ObsidianPill = IOSBadge

// MARK: - Numbers & Metrics (SF Pro Tabular Digits)

struct PnLText: View {
    enum Format {
        case usd, percent, plain
    }

    let value: Double
    var color: Color
    var format: Format = .usd
    var font: Font = IOSTheme.monoMetric

    var body: some View {
        Text(formatted)
            .font(font)
            .monospacedDigit()
            .contentTransition(.numericText(value: value))
            .foregroundStyle(color)
    }

    private var formatted: String {
        switch format {
        case .usd: return IOSTheme.formatUSD(value, signed: true)
        case .percent: return IOSTheme.formatPct(value)
        case .plain: return IOSTheme.formatPrice(value)
        }
    }
}

struct MetricTile: View {
    let label: String
    let value: String
    var valueColor: Color = IOSTheme.text
    var caption: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
            Text(value)
                .font(IOSTheme.monoMetric)
                .monospacedDigit()
                .foregroundStyle(valueColor)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            if let caption, !caption.isEmpty {
                Text(caption)
                    .font(IOSTheme.monoLabel)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.textMuted)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(IOSSpacing.sm)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }
}

// MARK: - Monochrome Flagship Button Styles (Robinhood / Revolut / Apple Wallet)

struct IOSPrimaryButtonStyle: ButtonStyle {
    var tint: Color = IOSTheme.primaryActionBg
    var foreground: Color = IOSTheme.primaryActionFg

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(foreground)
            .frame(maxWidth: .infinity, minHeight: 48)
            .padding(.horizontal, IOSSpacing.md)
            .background(tint.opacity(configuration.isPressed ? 0.82 : 1.0), in: Capsule())
            .scaleEffect(configuration.isPressed ? 0.985 : 1.0)
            .animation(.spring(response: 0.22, dampingFraction: 0.8), value: configuration.isPressed)
            .contentShape(Capsule())
    }
}

struct IOSSecondaryButtonStyle: ButtonStyle {
    var tint: Color = IOSTheme.text

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(tint.opacity(configuration.isPressed ? 0.72 : 1.0))
            .frame(maxWidth: .infinity, minHeight: 46)
            .padding(.horizontal, IOSSpacing.sm)
            .background(IOSTheme.surface.opacity(configuration.isPressed ? 0.75 : 1.0), in: Capsule())
            .scaleEffect(configuration.isPressed ? 0.985 : 1.0)
            .animation(.spring(response: 0.22, dampingFraction: 0.8), value: configuration.isPressed)
            .contentShape(Capsule())
    }
}

struct IOSDestructiveButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(Color.white)
            .frame(maxWidth: .infinity, minHeight: 48)
            .padding(.horizontal, IOSSpacing.sm)
            .background(IOSTheme.riskDanger.opacity(configuration.isPressed ? 0.82 : 1.0), in: Capsule())
            .scaleEffect(configuration.isPressed ? 0.985 : 1.0)
            .animation(.spring(response: 0.22, dampingFraction: 0.8), value: configuration.isPressed)
            .contentShape(Capsule())
    }
}

extension ButtonStyle where Self == IOSPrimaryButtonStyle {
    static var iosPrimary: IOSPrimaryButtonStyle { IOSPrimaryButtonStyle() }
    static func iosPrimary(tint: Color = IOSTheme.primaryActionBg, foreground: Color = IOSTheme.primaryActionFg) -> IOSPrimaryButtonStyle {
        IOSPrimaryButtonStyle(tint: tint, foreground: foreground)
    }
}

extension ButtonStyle where Self == IOSSecondaryButtonStyle {
    static var iosSecondary: IOSSecondaryButtonStyle { IOSSecondaryButtonStyle() }
    static func iosSecondary(tint: Color = IOSTheme.text) -> IOSSecondaryButtonStyle {
        IOSSecondaryButtonStyle(tint: tint)
    }
}

extension ButtonStyle where Self == IOSDestructiveButtonStyle {
    static var iosDestructive: IOSDestructiveButtonStyle { IOSDestructiveButtonStyle() }
}

// MARK: - Status Banner (Only Shown for Genuine Alerts / Errors)

struct IOSStatusBanner: View {
    enum Kind {
        case info, warning, error, success

        var color: Color {
            switch self {
            case .info: return IOSTheme.info
            case .warning: return IOSTheme.warning
            case .error: return IOSTheme.riskDanger
            case .success: return IOSTheme.riskSafe
            }
        }

        var icon: String {
            switch self {
            case .info: return "info.circle.fill"
            case .warning: return "exclamationmark.triangle.fill"
            case .error: return "xmark.octagon.fill"
            case .success: return "checkmark.circle.fill"
            }
        }
    }

    let message: String
    var kind: Kind = .info
    var onRetry: (() -> Void)? = nil
    var onDismiss: (() -> Void)? = nil

    var body: some View {
        HStack(alignment: .center, spacing: IOSSpacing.sm) {
            Image(systemName: kind.icon)
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(kind.color)
            Text(message)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 4)
            if let onRetry {
                Button(L10n.IOS.retry, action: onRetry)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(kind.color)
            }
            if let onDismiss {
                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.textMuted)
                        .frame(width: 28, height: 28)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, IOSSpacing.sm)
        .padding(.vertical, 10)
        .background(kind.color.opacity(0.11), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
    }
}

// MARK: - Empty State

struct IOSEmptyStateView: View {
    let title: String
    let message: String
    var systemImage: String = "tray"
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: IOSSpacing.sm) {
            Image(systemName: systemImage)
                .font(.system(size: 26, weight: .light))
                .foregroundStyle(IOSTheme.textMuted)
            Text(title)
                .font(IOSTheme.cardTitle)
                .foregroundStyle(IOSTheme.text)
            Text(message)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
                .multilineTextAlignment(.center)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.iosPrimary)
                    .frame(maxWidth: 200)
                    .padding(.top, IOSSpacing.xs)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, IOSSpacing.xl)
        .padding(.horizontal, IOSSpacing.md)
    }
}

// MARK: - Subtle Shimmer Skeleton (Only Shown on Cold First-Ever Empty Launch)

struct IOSShimmerModifier: ViewModifier {
    @State private var phase: CGFloat = -1.2

    func body(content: Content) -> some View {
        content
            .overlay(
                GeometryReader { geo in
                    LinearGradient(
                        colors: [
                            Color.clear,
                            IOSTheme.text.opacity(0.05),
                            IOSTheme.text.opacity(0.09),
                            IOSTheme.text.opacity(0.05),
                            Color.clear,
                        ],
                        startPoint: .leading,
                        endPoint: .trailing
                    )
                    .frame(width: geo.size.width * 0.75)
                    .offset(x: phase * geo.size.width)
                }
                .clipped()
            )
            .onAppear {
                #if DEBUG
                if UserDefaults.standard.bool(forKey: "uiTestMockMode") { return }
                #endif
                withAnimation(.linear(duration: 1.35).repeatForever(autoreverses: false)) {
                    phase = 1.4
                }
            }
    }
}

struct IOSSkeletonRows: View {
    var count: Int = 3

    var body: some View {
        VStack(spacing: 0) {
            ForEach(0..<max(1, count), id: \.self) { idx in
                HStack(spacing: IOSSpacing.sm) {
                    Circle()
                        .fill(IOSTheme.surface)
                        .frame(width: 34, height: 34)
                    VStack(alignment: .leading, spacing: 6) {
                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                            .fill(IOSTheme.surface)
                            .frame(width: idx == 0 ? 130 : 100, height: 13)
                        RoundedRectangle(cornerRadius: 4, style: .continuous)
                            .fill(IOSTheme.card)
                            .frame(width: 84, height: 10)
                    }
                    Spacer()
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(IOSTheme.surface)
                        .frame(width: 64, height: 14)
                }
                .padding(.vertical, 14)
                .modifier(IOSShimmerModifier())
                if idx < max(1, count) - 1 {
                    IOSHairlineDivider()
                }
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Subtle Tactile Press Style

struct IOSCardPressButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.985 : 1.0)
            .opacity(configuration.isPressed ? 0.86 : 1.0)
            .animation(.spring(response: 0.22, dampingFraction: 0.8), value: configuration.isPressed)
    }
}

extension ButtonStyle where Self == IOSCardPressButtonStyle {
    static var iosCardPress: IOSCardPressButtonStyle { IOSCardPressButtonStyle() }
}

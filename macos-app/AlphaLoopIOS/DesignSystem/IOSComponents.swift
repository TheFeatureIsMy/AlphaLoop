import SwiftUI

// MARK: - Badges

struct IOSBadge: View {
    let text: String
    var color: Color = IOSTheme.accent

    var body: some View {
        Text(text)
            .font(IOSTheme.badge)
            .monospacedDigit()
            .foregroundStyle(color)
            .lineLimit(1)
            .padding(.horizontal, IOSSpacing.xs)
            .padding(.vertical, IOSSpacing.xxs)
            .background(color.opacity(0.14), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }
}

typealias ObsidianPill = IOSBadge

// MARK: - Numbers & Metrics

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
        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
            Text(label)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textMuted)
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

// MARK: - Button Styles (min 44pt tap target, matte surfaces)

struct IOSPrimaryButtonStyle: ButtonStyle {
    var tint: Color = IOSTheme.accent
    var foreground: Color = IOSTheme.onAccent

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(IOSTheme.bodyStrong)
            .foregroundStyle(foreground)
            .frame(maxWidth: .infinity, minHeight: 44)
            .padding(.horizontal, IOSSpacing.md)
            .background(tint.opacity(configuration.isPressed ? 0.78 : 1.0), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            .contentShape(Rectangle())
    }
}

struct IOSSecondaryButtonStyle: ButtonStyle {
    var tint: Color = IOSTheme.text

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(IOSTheme.bodyStrong)
            .foregroundStyle(tint.opacity(configuration.isPressed ? 0.7 : 1.0))
            .frame(maxWidth: .infinity, minHeight: 44)
            .padding(.horizontal, IOSSpacing.sm)
            .background(IOSTheme.surfaceElevated.opacity(configuration.isPressed ? 0.75 : 1.0), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                    .stroke(IOSTheme.hairline, lineWidth: 0.5)
            )
            .contentShape(Rectangle())
    }
}

struct IOSDestructiveButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(IOSTheme.bodyStrong)
            .foregroundStyle(IOSTheme.riskDanger)
            .frame(maxWidth: .infinity, minHeight: 44)
            .padding(.horizontal, IOSSpacing.sm)
            .background(IOSTheme.riskDanger.opacity(configuration.isPressed ? 0.22 : 0.12), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                    .stroke(IOSTheme.riskDanger.opacity(0.35), lineWidth: 0.5)
            )
            .contentShape(Rectangle())
    }
}

extension ButtonStyle where Self == IOSPrimaryButtonStyle {
    static var iosPrimary: IOSPrimaryButtonStyle { IOSPrimaryButtonStyle() }
    static func iosPrimary(tint: Color = IOSTheme.accent, foreground: Color = IOSTheme.onAccent) -> IOSPrimaryButtonStyle {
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

// MARK: - Status Banner

struct IOSStatusBanner: View {
    enum Kind {
        case error, success, warning, info

        var color: Color {
            switch self {
            case .error: return IOSTheme.riskDanger
            case .success: return IOSTheme.riskSafe
            case .warning: return IOSTheme.warning
            case .info: return IOSTheme.info
            }
        }

        var icon: String {
            switch self {
            case .error: return "exclamationmark.octagon.fill"
            case .success: return "checkmark.circle.fill"
            case .warning: return "exclamationmark.triangle.fill"
            case .info: return "info.circle.fill"
            }
        }
    }

    let message: String
    var kind: Kind = .info
    var onRetry: (() -> Void)? = nil
    var onDismiss: (() -> Void)? = nil

    var body: some View {
        HStack(alignment: .top, spacing: IOSSpacing.sm) {
            Image(systemName: kind.icon)
                .font(IOSTheme.bodyText)
                .foregroundStyle(kind.color)
                .padding(.top, IOSSpacing.xxs)

            Text(message)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)

            if let onRetry {
                Button(action: onRetry) {
                    Text(L10n.IOS.retry)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(kind.color)
                        .frame(minWidth: 44, minHeight: 44, alignment: .trailing)
                }
                .buttonStyle(.plain)
            }

            if let onDismiss {
                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(width: 44, height: 44, alignment: .topTrailing)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(IOSSpacing.sm)
        .background(kind.color.opacity(0.1), in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                .stroke(kind.color.opacity(0.32), lineWidth: 0.5)
        )
    }
}

// MARK: - Empty State & Skeleton

struct IOSEmptyStateView: View {
    let title: String
    let message: String
    var systemImage: String = "tray"
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: IOSSpacing.sm) {
            Image(systemName: systemImage)
                .font(IOSTheme.heroNumber)
                .foregroundStyle(IOSTheme.textMuted)
            Text(title)
                .font(IOSTheme.cardTitle)
                .foregroundStyle(IOSTheme.text)
            Text(message)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
                .multilineTextAlignment(.center)
            if let actionTitle, let action {
                Button(actionTitle, action: action)
                    .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                    .padding(.top, IOSSpacing.xs)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, IOSSpacing.xl)
        .padding(.horizontal, IOSSpacing.md)
    }
}

// MARK: - Animated Shimmer Skeleton (Replaces Flat Dead Grey Placeholders)

struct IOSShimmerModifier: ViewModifier {
    @State private var phase: CGFloat = -1.2

    func body(content: Content) -> some View {
        content
            .overlay(
                GeometryReader { geo in
                    LinearGradient(
                        colors: [
                            Color.clear,
                            Color.white.opacity(0.08),
                            Color.white.opacity(0.14),
                            Color.white.opacity(0.08),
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
        VStack(spacing: IOSSpacing.sm) {
            ForEach(0..<max(1, count), id: \.self) { idx in
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack(spacing: IOSSpacing.sm) {
                        RoundedRectangle(cornerRadius: 11, style: .continuous)
                            .fill(IOSTheme.surfaceElevated)
                            .frame(width: 36, height: 36)
                        VStack(alignment: .leading, spacing: 6) {
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(IOSTheme.surfaceElevated)
                                .frame(width: idx == 0 ? 150 : 120, height: 14)
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(IOSTheme.surface)
                                .frame(width: 88, height: 10)
                        }
                        Spacer()
                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(IOSTheme.surfaceElevated)
                            .frame(width: 68, height: 16)
                    }
                    RoundedRectangle(cornerRadius: 4, style: .continuous)
                        .fill(IOSTheme.surface)
                        .frame(height: 6)
                }
                .iosCard(padding: IOSSpacing.sm)
                .modifier(IOSShimmerModifier())
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Tactile Card Press Style (Apple Wallet Physical Micro-Spring)

struct IOSCardPressButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.982 : 1.0)
            .opacity(configuration.isPressed ? 0.92 : 1.0)
            .animation(.spring(response: 0.24, dampingFraction: 0.78), value: configuration.isPressed)
    }
}

extension ButtonStyle where Self == IOSCardPressButtonStyle {
    static var iosCardPress: IOSCardPressButtonStyle { IOSCardPressButtonStyle() }
}

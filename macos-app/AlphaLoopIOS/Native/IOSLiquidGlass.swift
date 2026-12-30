import SwiftUI

// MARK: - Apple iOS 26 HIG Material Hierarchy
// Content surfaces stay crisp matte OLED so numbers, charts, and hairlines stay razor-sharp.
// Native iOS 26 `.glassEffect(...)` is reserved strictly for floating chrome and interactive controls.

/// Pure deep OLED canvas with a restrained top ambient mode wash (Paper amber / Live emerald).
struct IOSLiquidGlassBackdrop: View {
    var modeAccent: Color = IOSTheme.accent

    var body: some View {
        ZStack {
            IOSTheme.background.ignoresSafeArea()
            LinearGradient(
                colors: [modeAccent.opacity(0.09), modeAccent.opacity(0.02), .clear],
                startPoint: .top,
                endPoint: UnitPoint(x: 0.5, y: 0.32)
            )
            .ignoresSafeArea()
        }
    }
}

/// Crisp matte OLED content card — never applies refractive glass on scrolling data.
struct IOSMatteCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var cornerRadius: CGFloat = 16
    var padding: CGFloat = 16

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(IOSTheme.card, in: shape)
            .overlay(
                shape.stroke(
                    accentBorder ?? IOSTheme.border,
                    lineWidth: accentBorder == nil ? 0.6 : 1.0
                )
            )
    }
}

/// True iOS 26 Liquid Glass capsule — reserved strictly for floating interactive chrome.
struct IOSLiquidGlassCapsuleModifier: ViewModifier {
    var tint: Color? = nil
    var interactive: Bool = true

    func body(content: Content) -> some View {
        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            if let tint {
                if interactive {
                    content.glassEffect(.regular.tint(tint.opacity(0.18)).interactive(), in: Capsule())
                } else {
                    content.glassEffect(.regular.tint(tint.opacity(0.14)), in: Capsule())
                }
            } else {
                if interactive {
                    content.glassEffect(.regular.interactive(), in: Capsule())
                } else {
                    content.glassEffect(.regular, in: Capsule())
                }
            }
        } else {
            fallbackCapsule(content)
        }
        #else
        fallbackCapsule(content)
        #endif
    }

    private func fallbackCapsule<V: View>(_ view: V) -> some View {
        view
            .background {
                ZStack {
                    Capsule().fill(.ultraThinMaterial)
                    if let tint {
                        Capsule().fill(tint.opacity(0.12))
                    }
                }
            }
            .overlay(Capsule().stroke(Color.white.opacity(0.16), lineWidth: 0.6))
            .clipShape(Capsule())
    }
}

/// Container that groups sibling floating Liquid Glass controls on iOS 26+.
struct IOSGlassGroup<Content: View>: View {
    let spacing: CGFloat
    @ViewBuilder let content: () -> Content

    init(spacing: CGFloat = 8, @ViewBuilder content: @escaping () -> Content) {
        self.spacing = spacing
        self.content = content
    }

    var body: some View {
        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            GlassEffectContainer(spacing: spacing) {
                content()
            }
        } else {
            content()
        }
        #else
        content()
        #endif
    }
}

extension View {
    /// Crisp matte OLED content card (no glass blur on scrolling content).
    func liquidGlassCard(
        tint: Color? = nil,
        cornerRadius: CGFloat = 16,
        padding: CGFloat = 16,
        interactive: Bool = false
    ) -> some View {
        modifier(IOSMatteCardModifier(accentBorder: tint, cornerRadius: cornerRadius, padding: padding))
    }

    /// True iOS 26 Liquid Glass capsule for floating chrome & controls.
    func liquidGlassCapsule(tint: Color? = nil, interactive: Bool = true) -> some View {
        modifier(IOSLiquidGlassCapsuleModifier(tint: tint, interactive: interactive))
    }
}

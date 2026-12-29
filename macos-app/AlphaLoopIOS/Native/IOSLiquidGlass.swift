import SwiftUI

// MARK: - iOS 26 Liquid Glass Design Primitives (Native .glassEffect + Pre-iOS 26 Refractive Fallback)

/// Atmospheric dark OLED backdrop with subtle optical light sources so Liquid Glass
/// panels have genuine depth and color to refract instead of flat black.
struct IOSLiquidGlassBackdrop: View {
    var modeAccent: Color = IOSTheme.accent

    var body: some View {
        ZStack {
            Color(hex: "05070B").ignoresSafeArea()

            // Primary refractive light bloom (top-left, shifts with PAPER / DEMO / LIVE)
            RadialGradient(
                colors: [modeAccent.opacity(0.22), modeAccent.opacity(0.05), .clear],
                center: UnitPoint(x: 0.18, y: 0.06),
                startRadius: 12,
                endRadius: 360
            )
            .ignoresSafeArea()

            // Secondary sapphire ambient orb (mid-right)
            RadialGradient(
                colors: [IOSTheme.info.opacity(0.14), IOSTheme.info.opacity(0.03), .clear],
                center: UnitPoint(x: 0.92, y: 0.42),
                startRadius: 10,
                endRadius: 320
            )
            .ignoresSafeArea()

            // Subtle emerald base reflection (bottom-left)
            RadialGradient(
                colors: [IOSTheme.bull.opacity(0.10), .clear],
                center: UnitPoint(x: 0.12, y: 0.92),
                startRadius: 10,
                endRadius: 300
            )
            .ignoresSafeArea()
        }
    }
}

/// Adaptive Liquid Glass card container.
/// Uses Apple's native iOS 26 `.glassEffect(...)` when compiled with Xcode 26 SDK on iOS 26+,
/// and renders a multi-layer specular frosted glass material on earlier SDKs / iOS 17–18.
struct IOSLiquidGlassCardModifier: ViewModifier {
    var tint: Color? = nil
    var cornerRadius: CGFloat = 20
    var padding: CGFloat = 16
    var interactive: Bool = false

    func body(content: Content) -> some View {
        let padded = content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)

        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            if let tint {
                if interactive {
                    padded.glassEffect(.regular.tint(tint.opacity(0.16)).interactive(), in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
                } else {
                    padded.glassEffect(.regular.tint(tint.opacity(0.14)), in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
                }
            } else {
                if interactive {
                    padded.glassEffect(.regular.interactive(), in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
                } else {
                    padded.glassEffect(.regular, in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
                }
            }
        } else {
            fallbackGlass(padded)
        }
        #else
        fallbackGlass(padded)
        #endif
    }

    private func fallbackGlass<V: View>(_ view: V) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        return view
            .background {
                ZStack {
                    shape.fill(.ultraThinMaterial)
                    shape.fill(
                        LinearGradient(
                            colors: [
                                (tint ?? Color.white).opacity(tint == nil ? 0.08 : 0.14),
                                Color.white.opacity(0.02),
                                Color.black.opacity(0.28),
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                }
            }
            .overlay(
                shape.stroke(
                    LinearGradient(
                        colors: [
                            Color.white.opacity(0.32),
                            (tint ?? Color.white).opacity(0.18),
                            Color.white.opacity(0.05),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 0.9
                )
            )
            .shadow(color: Color.black.opacity(0.35), radius: 14, x: 0, y: 8)
            .clipShape(shape)
    }
}

/// Adaptive Liquid Glass capsule pill for floating mode switchers, status chips, and controls.
struct IOSLiquidGlassCapsuleModifier: ViewModifier {
    var tint: Color? = nil
    var interactive: Bool = true

    func body(content: Content) -> some View {
        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            if let tint {
                if interactive {
                    content.glassEffect(.regular.tint(tint.opacity(0.22)).interactive(), in: Capsule())
                } else {
                    content.glassEffect(.regular.tint(tint.opacity(0.18)), in: Capsule())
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
                        Capsule().fill(tint.opacity(0.14))
                    }
                }
            }
            .overlay(
                Capsule().stroke(
                    LinearGradient(
                        colors: [Color.white.opacity(0.34), (tint ?? Color.white).opacity(0.16), Color.white.opacity(0.06)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 0.85
                )
            )
            .clipShape(Capsule())
    }
}

/// Container that groups sibling Liquid Glass controls so iOS 26 renders fluid morphing transitions.
struct IOSGlassGroup<Content: View>: View {
    let spacing: CGFloat
    @ViewBuilder let content: () -> Content

    init(spacing: CGFloat = 10, @ViewBuilder content: @escaping () -> Content) {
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
    func liquidGlassCard(
        tint: Color? = nil,
        cornerRadius: CGFloat = 20,
        padding: CGFloat = 16,
        interactive: Bool = false
    ) -> some View {
        modifier(IOSLiquidGlassCardModifier(tint: tint, cornerRadius: cornerRadius, padding: padding, interactive: interactive))
    }

    func liquidGlassCapsule(tint: Color? = nil, interactive: Bool = true) -> some View {
        modifier(IOSLiquidGlassCapsuleModifier(tint: tint, interactive: interactive))
    }
}

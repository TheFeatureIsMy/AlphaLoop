import SwiftUI

/// Matte OLED Obsidian backdrop with ultra-subtle channel luminance at top edge.
struct IOSMatteBackdrop: View {
    let modeAccent: Color

    var body: some View {
        ZStack {
            IOSTheme.background
            RadialGradient(
                colors: [modeAccent.opacity(0.06), Color.clear],
                center: .top,
                startRadius: 8,
                endRadius: 420
            )
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
    }
}

/// Matte carbon data container (used for high-density positions, bots, signals, and rules).
struct IOSMatteCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var cornerRadius: CGFloat = IOSRadius.lg
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        content
            .padding(padding)
            .background(IOSTheme.card, in: shape)
            .overlay(
                shape.stroke(
                    accentBorder.map { $0.opacity(0.42) } ?? IOSTheme.hairline,
                    lineWidth: accentBorder == nil ? 0.5 : 1
                )
            )
    }
}

/// Real native iOS Gaussian blur surface (`Material.ultraThinMaterial`) with Fresnel top-lit specular hairline.
/// Reserved strictly for floating chrome: toasts, controls, mode switchers, and overlays so underlying content genuinely blurs.
struct IOSFrostedChromeModifier: ViewModifier {
    var cornerRadius: CGFloat = IOSRadius.lg
    var accentBorder: Color? = nil
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        content
            .padding(padding)
            .background(.ultraThinMaterial, in: shape)
            .overlay(
                shape.stroke(
                    LinearGradient(
                        colors: [
                            accentBorder.map { $0.opacity(0.55) } ?? Color.white.opacity(0.24),
                            Color.white.opacity(0.06),
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 0.75
                )
            )
            .shadow(color: Color.black.opacity(0.32), radius: 16, x: 0, y: 8)
    }
}

/// Applies real native Gaussian blur to SwiftUI NavigationBar and TabBar chrome.
struct IOSGlassNavigationChromeModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .toolbarBackground(.ultraThinMaterial, for: .navigationBar)
            .toolbarBackground(.ultraThinMaterial, for: .tabBar)
    }
}

/// Native iOS frosted bottom sheet presentation with real Gaussian blur backdrop.
struct IOSFrostedSheetModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .presentationBackground(.ultraThinMaterial)
            .presentationCornerRadius(28)
            .presentationDragIndicator(.visible)
    }
}

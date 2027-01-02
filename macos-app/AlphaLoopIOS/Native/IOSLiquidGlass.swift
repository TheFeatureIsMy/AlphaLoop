import SwiftUI

/// Clean achromatic backdrop — zero tinted neon fog.
struct IOSMatteBackdrop: View {
    let modeAccent: Color

    var body: some View {
        IOSTheme.background
            .ignoresSafeArea()
            .allowsHitTesting(false)
    }
}

/// Real native iOS Gaussian blur surface reserved strictly for floating overlays (toasts, sticky docks, sheets).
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
                shape.stroke(accentBorder?.opacity(0.42) ?? IOSTheme.hairline, lineWidth: 0.5)
            )
            .shadow(color: Color.black.opacity(0.18), radius: 14, x: 0, y: 6)
    }
}

/// Native iOS frosted chrome on NavigationBar and TabBar.
struct IOSGlassNavigationChromeModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .toolbarBackground(.ultraThinMaterial, for: .navigationBar)
            .toolbarBackground(.ultraThinMaterial, for: .tabBar)
    }
}

/// Native iOS bottom sheet presentation with crisp corner radius & drag indicator.
struct IOSFrostedSheetModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .presentationBackground(IOSTheme.background)
            .presentationCornerRadius(28)
            .presentationDragIndicator(.visible)
    }
}

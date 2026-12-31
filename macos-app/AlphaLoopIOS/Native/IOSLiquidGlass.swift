import SwiftUI

/// Matte OLED ambient backdrop with pure matte surfaces.
struct IOSMatteBackdrop: View {
    let modeAccent: Color

    var body: some View {
        ZStack {
            Color(hex: "000000")
            RadialGradient(
                colors: [modeAccent.opacity(0.07), Color.clear],
                center: .top,
                startRadius: 10,
                endRadius: 520
            )
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
    }
}

struct IOSMatteCardModifier: ViewModifier {
    var accentBorder: Color? = nil
    var cornerRadius: CGFloat = IOSRadius.md
    var padding: CGFloat = IOSSpacing.md

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                    .stroke(
                        accentBorder.map { $0.opacity(0.45) } ?? IOSTheme.hairline,
                        lineWidth: accentBorder == nil ? 0.5 : 1
                    )
            )
    }
}

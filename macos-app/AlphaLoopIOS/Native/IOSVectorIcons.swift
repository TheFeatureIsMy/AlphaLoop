import SwiftUI

// MARK: - Bespoke Precision Vector Icon Library (Zero Emoji — Quant Terminal Aesthetic)

enum ALIconKind {
    case pulseECG
    case reticle
    case starIntel
    case shieldCheck
    case harvestTrend
    case radarSweep
    case leverageBolt
    case orderTicket
    case modeSwap
    case alphaHex
    case newsWire
    case playArrow
    case lockVault
}

struct ALVectorIcon: View {
    let kind: ALIconKind
    var size: CGFloat = 16
    var lineWidth: CGFloat = 1.8
    var color: Color = IOSTheme.text

    var body: some View {
        ALIconShape(kind: kind)
            .stroke(
                color,
                style: StrokeStyle(lineWidth: lineWidth, lineCap: .round, lineJoin: .round)
            )
            .frame(width: size, height: size)
    }
}

struct ALIconShape: Shape {
    let kind: ALIconKind

    func path(in rect: CGRect) -> Path {
        let w = rect.width
        let h = rect.height
        let sx = w / 24.0
        let sy = h / 24.0
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x * sx, y: rect.minY + y * sy)
        }

        var p = Path()
        switch kind {
        case .pulseECG:
            p.move(to: pt(2.5, 12))
            p.addLine(to: pt(6.8, 12))
            p.addLine(to: pt(9.5, 5.5))
            p.addLine(to: pt(13.8, 18.5))
            p.addLine(to: pt(16.6, 12))
            p.addLine(to: pt(21.5, 12))

        case .reticle:
            p.addEllipse(in: CGRect(x: rect.minX + 4 * sx, y: rect.minY + 4 * sy, width: 16 * sx, height: 16 * sy))
            p.addEllipse(in: CGRect(x: rect.minX + 9.5 * sx, y: rect.minY + 9.5 * sy, width: 5 * sx, height: 5 * sy))
            p.move(to: pt(12, 2)); p.addLine(to: pt(12, 6))
            p.move(to: pt(12, 18)); p.addLine(to: pt(12, 22))
            p.move(to: pt(2, 12)); p.addLine(to: pt(6, 12))
            p.move(to: pt(18, 12)); p.addLine(to: pt(22, 12))

        case .starIntel:
            p.move(to: pt(12, 2.5))
            p.addLine(to: pt(14.5, 9.2))
            p.addLine(to: pt(21.5, 12))
            p.addLine(to: pt(14.5, 14.8))
            p.addLine(to: pt(12, 21.5))
            p.addLine(to: pt(9.5, 14.8))
            p.addLine(to: pt(2.5, 12))
            p.addLine(to: pt(9.5, 9.2))
            p.closeSubpath()

        case .shieldCheck:
            p.move(to: pt(12, 2.5))
            p.addLine(to: pt(20, 6))
            p.addLine(to: pt(20, 11.8))
            p.addCurve(to: pt(12, 21.5), control1: pt(20, 16.8), control2: pt(16.6, 20.1))
            p.addCurve(to: pt(4, 11.8), control1: pt(7.4, 20.1), control2: pt(4, 16.8))
            p.addLine(to: pt(4, 6))
            p.closeSubpath()
            p.move(to: pt(8.8, 12.2))
            p.addLine(to: pt(11.1, 14.5))
            p.addLine(to: pt(15.6, 9.6))

        case .harvestTrend:
            p.move(to: pt(3.5, 17.5))
            p.addLine(to: pt(9.2, 11.8))
            p.addLine(to: pt(13.2, 15.2))
            p.addLine(to: pt(20.5, 6.8))
            p.move(to: pt(15.5, 6.8))
            p.addLine(to: pt(20.5, 6.8))
            p.addLine(to: pt(20.5, 11.8))

        case .radarSweep:
            p.addEllipse(in: CGRect(x: rect.minX + 3 * sx, y: rect.minY + 3 * sy, width: 18 * sx, height: 18 * sy))
            p.addEllipse(in: CGRect(x: rect.minX + 7.5 * sx, y: rect.minY + 7.5 * sy, width: 9 * sx, height: 9 * sy))
            p.move(to: pt(12, 12)); p.addLine(to: pt(18.2, 5.8))

        case .leverageBolt:
            p.move(to: pt(13.2, 2.5))
            p.addLine(to: pt(4.8, 13.5))
            p.addLine(to: pt(11.5, 13.5))
            p.addLine(to: pt(10.5, 21.5))
            p.addLine(to: pt(19.2, 10.5))
            p.addLine(to: pt(12.5, 10.5))
            p.closeSubpath()

        case .orderTicket:
            p.addRoundedRect(in: CGRect(x: rect.minX + 4 * sx, y: rect.minY + 3.5 * sy, width: 16 * sx, height: 17 * sy), cornerSize: CGSize(width: 3 * sx, height: 3 * sy))
            p.move(to: pt(8, 8.5)); p.addLine(to: pt(16, 8.5))
            p.move(to: pt(8, 12.5)); p.addLine(to: pt(16, 12.5))
            p.move(to: pt(8, 16.5)); p.addLine(to: pt(12.5, 16.5))

        case .modeSwap:
            p.move(to: pt(5, 8)); p.addLine(to: pt(19, 8))
            p.move(to: pt(15.5, 4.5)); p.addLine(to: pt(19, 8)); p.addLine(to: pt(15.5, 11.5))
            p.move(to: pt(19, 16)); p.addLine(to: pt(5, 16))
            p.move(to: pt(8.5, 12.5)); p.addLine(to: pt(5, 16)); p.addLine(to: pt(8.5, 19.5))

        case .alphaHex:
            p.move(to: pt(12, 2.2))
            p.addLine(to: pt(20.5, 7.1))
            p.addLine(to: pt(20.5, 16.9))
            p.addLine(to: pt(12, 21.8))
            p.addLine(to: pt(3.5, 16.9))
            p.addLine(to: pt(3.5, 7.1))
            p.closeSubpath()
            p.move(to: pt(8.5, 15.8))
            p.addLine(to: pt(12, 7.5))
            p.addLine(to: pt(15.5, 15.8))
            p.move(to: pt(9.8, 13.2))
            p.addLine(to: pt(14.2, 13.2))

        case .newsWire:
            p.move(to: pt(4, 6)); p.addLine(to: pt(20, 6))
            p.move(to: pt(4, 12)); p.addLine(to: pt(15, 12))
            p.move(to: pt(4, 18)); p.addLine(to: pt(18, 18))

        case .playArrow:
            p.move(to: pt(7, 4.5))
            p.addLine(to: pt(19.5, 12))
            p.addLine(to: pt(7, 19.5))
            p.closeSubpath()

        case .lockVault:
            p.addRoundedRect(in: CGRect(x: rect.minX + 5 * sx, y: rect.minY + 10.5 * sy, width: 14 * sx, height: 10 * sy), cornerSize: CGSize(width: 2.5 * sx, height: 2.5 * sy))
            p.move(to: pt(8, 10.5))
            p.addLine(to: pt(8, 7.5))
            p.addCurve(to: pt(16, 7.5), control1: pt(8, 3.8), control2: pt(16, 3.8))
            p.addLine(to: pt(16, 10.5))
        }
        return p
    }
}

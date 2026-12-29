import SwiftUI

// MARK: - Obsidian Pill Badge

struct ObsidianPill: View {
    let text: String
    var color: Color = IOSTheme.accent

    var body: some View {
        Text(text)
            .font(IOSTheme.monoLabel)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(color.opacity(0.14))
            .overlay(
                Capsule().stroke(color.opacity(0.38), lineWidth: 0.8)
            )
            .foregroundStyle(color)
            .clipShape(Capsule())
    }
}

// MARK: - Unified 3-Mode Account Switcher

struct IOSAccountModeStrip: View {
    @Binding var mode: IOSAccountMode

    var body: some View {
        HStack(spacing: 4) {
            ForEach(IOSAccountMode.allCases) { item in
                let selected = item == mode
                Button {
                    withAnimation(.snappy(duration: 0.2)) {
                        mode = item
                    }
                } label: {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(selected ? item.accentColor : IOSTheme.textMuted.opacity(0.4))
                            .frame(width: 6, height: 6)
                        Text(item.shortLabel)
                            .font(.system(size: 11, weight: .bold, design: .monospaced))
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(selected ? item.accentColor.opacity(0.18) : Color.clear)
                    .foregroundStyle(selected ? item.accentColor : IOSTheme.textSecondary)
                    .overlay(
                        Capsule().stroke(selected ? item.accentColor.opacity(0.45) : Color.clear, lineWidth: 1)
                    )
                    .clipShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(3)
        .background(IOSTheme.surface)
        .overlay(Capsule().stroke(IOSTheme.border, lineWidth: 1))
        .clipShape(Capsule())
        .sensoryFeedback(.selection, trigger: mode)
    }
}

// MARK: - SL / Entry / TP Visual Range Bar

struct IOSSLTPProgressBar: View {
    let entry: Double
    let current: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let side: String

    private var normalizedProgress: Double? {
        guard let sl = stopLoss, let tp = takeProfit, sl != tp else { return nil }
        let isShort = side.lowercased() == "short" || side.lowercased() == "sell"
        let low = isShort ? tp : sl
        let high = isShort ? sl : tp
        let span = high - low
        guard span > 0 else { return nil }
        let raw = isShort ? (high - current) / span : (current - low) / span
        return min(max(raw, 0), 1)
    }

    var body: some View {
        if let ratio = normalizedProgress, let sl = stopLoss, let tp = takeProfit {
            VStack(spacing: 4) {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(IOSTheme.surfaceElevated)
                        Capsule()
                            .fill(
                                LinearGradient(
                                    colors: [IOSTheme.bear.opacity(0.75), IOSTheme.accent, IOSTheme.bull],
                                    startPoint: .leading,
                                    endPoint: .trailing
                                )
                            )
                            .frame(width: max(8, geo.size.width * ratio))
                        Circle()
                            .fill(IOSTheme.platinum)
                            .frame(width: 8, height: 8)
                            .offset(x: max(0, min(geo.size.width - 8, geo.size.width * ratio - 4)))
                    }
                }
                .frame(height: 6)

                HStack {
                    Text("SL \(IOSTheme.formatPrice(sl))")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(IOSTheme.bear.opacity(0.85))
                        .monospacedDigit()
                    Spacer()
                    Text("TP \(IOSTheme.formatPrice(tp))")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(IOSTheme.bull.opacity(0.85))
                        .monospacedDigit()
                }
            }
        }
    }
}

// MARK: - Native Equity Sparkline

struct IOSEquitySparklineView: View {
    let values: [Double]
    let lineColor: Color

    var body: some View {
        GeometryReader { geo in
            if values.count >= 2, let minVal = values.min(), let maxVal = values.max() {
                let span = max(maxVal - minVal, 1e-6)
                let stepX = geo.size.width / CGFloat(values.count - 1)
                let points: [CGPoint] = values.enumerated().map { idx, val in
                    let x = CGFloat(idx) * stepX
                    let normY = (val - minVal) / span
                    let y = geo.size.height * (1 - CGFloat(normY))
                    return CGPoint(x: x, y: y)
                }

                ZStack {
                    Path { path in
                        guard let first = points.first, let last = points.last else { return }
                        path.move(to: CGPoint(x: first.x, y: geo.size.height))
                        path.addLine(to: first)
                        for pt in points.dropFirst() {
                            path.addLine(to: pt)
                        }
                        path.addLine(to: CGPoint(x: last.x, y: geo.size.height))
                        path.closeSubpath()
                    }
                    .fill(
                        LinearGradient(
                            colors: [lineColor.opacity(0.28), lineColor.opacity(0.01)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )

                    Path { path in
                        guard let first = points.first else { return }
                        path.move(to: first)
                        for pt in points.dropFirst() {
                            path.addLine(to: pt)
                        }
                    }
                    .stroke(lineColor, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                }
            } else {
                Capsule()
                    .fill(IOSTheme.border)
                    .frame(height: 1.5)
                    .frame(maxHeight: .infinity, alignment: .center)
            }
        }
    }
}

// MARK: - Fail-Safe Slide-to-Emergency-Stop Control

struct IOSSlideToEmergencyStopView: View {
    let isLocked: Bool
    let isBusy: Bool
    let onTrigger: () -> Void

    @State private var dragOffset: CGFloat = 0
    @State private var triggered = false

    private let thumbSize: CGFloat = 48
    private let trackHeight: CGFloat = 56

    var body: some View {
        GeometryReader { geo in
            let maxOffset = max(1, geo.size.width - thumbSize - 8)
            let progress = min(max(dragOffset / maxOffset, 0), 1)

            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 16)
                    .fill(IOSTheme.bear.opacity(isLocked ? 0.25 : 0.14 + progress * 0.22))
                    .overlay(
                        RoundedRectangle(cornerRadius: 16)
                            .stroke(IOSTheme.bear.opacity(0.55), lineWidth: 1.2)
                    )

                HStack {
                    Spacer()
                    if isBusy {
                        ProgressView().tint(IOSTheme.bear)
                    } else {
                        Text(isLocked ? "系统已处于急停锁定状态" : "右滑触发全局急停（需 Face ID）")
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(IOSTheme.bear.opacity(isLocked ? 0.9 : max(0.35, 1 - progress)))
                    }
                    Spacer()
                }
                .padding(.leading, isLocked ? 0 : thumbSize * 0.6)

                if !isLocked {
                    RoundedRectangle(cornerRadius: 13)
                        .fill(IOSTheme.bear)
                        .frame(width: thumbSize, height: thumbSize)
                        .overlay(
                            Image(systemName: progress > 0.85 ? "checkmark" : "power")
                                .font(.system(size: 18, weight: .heavy))
                                .foregroundStyle(.white)
                        )
                        .padding(4)
                        .offset(x: dragOffset)
                        .gesture(
                            DragGesture()
                                .onChanged { value in
                                    guard !isBusy else { return }
                                    dragOffset = min(max(0, value.translation.width), maxOffset)
                                }
                                .onEnded { _ in
                                    guard !isBusy else { return }
                                    if dragOffset >= maxOffset * 0.82 {
                                        triggered.toggle()
                                        onTrigger()
                                    }
                                    withAnimation(.spring(response: 0.35, dampingFraction: 0.78)) {
                                        dragOffset = 0
                                    }
                                }
                        )
                }
            }
        }
        .frame(height: trackHeight)
        .sensoryFeedback(.warning, trigger: triggered)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("全局急停滑块")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction {
            if !isLocked && !isBusy { onTrigger() }
        }
    }
}

// MARK: - Retained CometDial & SloshTank (for risk/readiness accents)

struct CometDialView: View {
    let value: Double
    let maxValue: Double
    let unit: String
    let label: String
    var accent: Color = IOSTheme.accent
    var size: CGFloat = 78

    private var ratio: Double {
        guard maxValue > 0 else { return 0 }
        return min(max(value / maxValue, 0), 1)
    }

    var body: some View {
        ZStack {
            Circle().stroke(Color.white.opacity(0.08), lineWidth: 5.5)
            Circle()
                .trim(from: 0, to: ratio)
                .stroke(
                    AngularGradient(colors: [accent.opacity(0.25), accent], center: .center),
                    style: StrokeStyle(lineWidth: 5.5, lineCap: .round)
                )
                .rotationEffect(.degrees(-90))
            VStack(spacing: 1) {
                HStack(alignment: .firstTextBaseline, spacing: 1) {
                    Text("\(Int(value.rounded()))")
                        .font(.system(size: size * 0.24, weight: .bold, design: .monospaced))
                        .foregroundStyle(IOSTheme.text)
                        .monospacedDigit()
                    Text(unit)
                        .font(.system(size: size * 0.12, weight: .medium, design: .monospaced))
                        .foregroundStyle(IOSTheme.textMuted)
                }
                Text(label)
                    .font(.system(size: max(8, size * 0.1), weight: .semibold, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
        .frame(width: size, height: size)
    }
}

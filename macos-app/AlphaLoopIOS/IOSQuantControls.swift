import SwiftUI

// MARK: - Clean Flat Semantic Tag (Never Nested Glass)

struct ObsidianPill: View {
    let text: String
    var color: Color = IOSTheme.accent

    var body: some View {
        Text(text)
            .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(color.opacity(0.14), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .foregroundStyle(color)
    }
}

// MARK: - OKX / Binance Dual Account Mode Switcher (True Floating Liquid Glass Chrome)

struct IOSAccountModeStrip: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    var body: some View {
        IOSGlassGroup(spacing: 2) {
            HStack(spacing: 2) {
                ForEach(IOSAccountMode.allCases) { item in
                    let selected = item == mode
                    Button {
                        onSelect(item)
                    } label: {
                        Text(item.shortLabel)
                            .font(.system(size: 12, weight: .semibold))
                            .padding(.horizontal, 11)
                            .padding(.vertical, 5)
                            .background(selected ? item.accentColor : Color.clear, in: Capsule())
                            .foregroundStyle(selected ? IOSTheme.onAccent : IOSTheme.textSecondary)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(3)
            .liquidGlassCapsule(tint: mode.accentColor, interactive: true)
        }
    }
}

// MARK: - OKX / Binance Style Branded Full-Screen Mode Switch Curtain

struct IOSModeSwitchCurtainView: View {
    let targetMode: IOSAccountMode

    var body: some View {
        ZStack {
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea()

            RadialGradient(
                colors: [targetMode.accentColor.opacity(0.28), Color.black.opacity(0.94)],
                center: UnitPoint(x: 0.5, y: 0.42),
                startRadius: 20,
                endRadius: 340
            )
            .ignoresSafeArea()

            VStack(spacing: 16) {
                ZStack {
                    RoundedRectangle(cornerRadius: 22, style: .continuous)
                        .fill(targetMode.accentColor.opacity(0.15))
                        .frame(width: 72, height: 72)
                        .overlay(
                            RoundedRectangle(cornerRadius: 22, style: .continuous)
                                .stroke(targetMode.accentColor.opacity(0.45), lineWidth: 1)
                        )
                    ALVectorIcon(
                        kind: targetMode == .live ? .leverageBolt : .alphaHex,
                        size: 30,
                        lineWidth: 2.0,
                        color: targetMode.accentColor
                    )
                }

                VStack(spacing: 6) {
                    Text("已切换至\(targetMode.displayName)")
                        .font(.system(size: 20, weight: .bold))
                        .foregroundStyle(IOSTheme.platinum)
                    Text(targetMode.switchSubtitle)
                        .font(.system(size: 13))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 36)
                }
            }
        }
        .transition(.opacity.combined(with: .scale(scale: 1.03)))
    }
}

// MARK: - Precision Metric Ring (Flat Matte, Zero Glass Nesting)

struct IOSRadialGaugeCard: View {
    let progress: Double
    let valueText: String
    let title: String
    let subtitle: String
    let accent: Color

    var body: some View {
        VStack(spacing: 8) {
            ZStack {
                Circle()
                    .stroke(Color.white.opacity(0.08), lineWidth: 4.5)
                Circle()
                    .trim(from: 0, to: min(max(progress, 0.04), 1.0))
                    .stroke(accent, style: StrokeStyle(lineWidth: 4.5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text(valueText)
                    .font(.system(size: 12.5, weight: .bold, design: .monospaced))
                    .foregroundStyle(IOSTheme.platinum)
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            .frame(width: 54, height: 54)

            VStack(spacing: 2) {
                Text(title)
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(IOSTheme.text)
                    .lineLimit(1)
                Text(subtitle)
                    .font(.system(size: 10))
                    .foregroundStyle(IOSTheme.textMuted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 12)
    }
}

// MARK: - Live Strategy Heartbeat ECG Wave

struct IOSMiniECGWaveView: View {
    var color: Color = IOSTheme.bull
    var isRunning: Bool = true

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0, paused: !isRunning)) { timeline in
            Canvas { context, size in
                let phase = isRunning ? timeline.date.timeIntervalSinceReferenceDate * 32.0 : 0
                let midY = size.height * 0.52
                var path = Path()
                let w = max(1, Int(size.width))
                for xInt in 0..<w {
                    let x = CGFloat(xInt)
                    let t = (Double(xInt) + phase).truncatingRemainder(dividingBy: 48.0)
                    var y = midY
                    if isRunning {
                        if t > 14 && t < 18 {
                            y -= CGFloat((t - 14) * 2.0)
                        } else if t >= 18 && t < 22 {
                            y += CGFloat((t - 18) * 2.8 - 8.0)
                        } else if t >= 22 && t < 26 {
                            y = midY + CGFloat((26 - t) * 1.3)
                        }
                    }
                    if xInt == 0 {
                        path.move(to: CGPoint(x: x, y: y))
                    } else {
                        path.addLine(to: CGPoint(x: x, y: y))
                    }
                }
                context.stroke(
                    path,
                    with: .color(color),
                    style: StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round)
                )
            }
        }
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
                        Capsule().fill(Color.white.opacity(0.08))
                        Capsule()
                            .fill(
                                LinearGradient(
                                    colors: [IOSTheme.bear.opacity(0.75), IOSTheme.accent, IOSTheme.bull],
                                    startPoint: .leading,
                                    endPoint: .trailing
                                )
                            )
                            .frame(width: max(6, geo.size.width * ratio))
                        Circle()
                            .fill(IOSTheme.platinum)
                            .frame(width: 7, height: 7)
                            .offset(x: max(0, min(geo.size.width - 7, geo.size.width * ratio - 3.5)))
                    }
                }
                .frame(height: 4)

                HStack {
                    Text("止损 \(IOSTheme.formatPrice(sl))")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(IOSTheme.textMuted)
                        .monospacedDigit()
                    Spacer()
                    Text("止盈 \(IOSTheme.formatPrice(tp))")
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(IOSTheme.textMuted)
                        .monospacedDigit()
                }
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

    private let thumbSize: CGFloat = 46
    private let trackHeight: CGFloat = 54

    var body: some View {
        GeometryReader { geo in
            let maxOffset = max(1, geo.size.width - thumbSize - 8)
            let progress = min(max(dragOffset / maxOffset, 0), 1)

            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .fill(IOSTheme.bear.opacity(isLocked ? 0.22 : 0.12 + progress * 0.20))
                    .overlay(
                        RoundedRectangle(cornerRadius: 15, style: .continuous)
                            .stroke(IOSTheme.bear.opacity(0.45), lineWidth: 1)
                    )

                HStack {
                    Spacer()
                    if isBusy {
                        ProgressView().tint(IOSTheme.bear)
                    } else {
                        Text(isLocked ? "系统已处于急停锁定状态" : "右滑触发全局急停（需 Face ID）")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(IOSTheme.bear.opacity(isLocked ? 0.9 : max(0.35, 1 - progress)))
                    }
                    Spacer()
                }
                .padding(.leading, isLocked ? 0 : thumbSize * 0.6)

                if !isLocked {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(IOSTheme.bear)
                        .frame(width: thumbSize, height: thumbSize)
                        .overlay(
                            Image(systemName: progress > 0.85 ? "checkmark" : "power")
                                .font(.system(size: 17, weight: .bold))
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

import SwiftUI

// MARK: - Obsidian Pill Badge

struct ObsidianPill: View {
    let text: String
    var color: Color = IOSTheme.accent

    var body: some View {
        Text(text)
            .font(IOSTheme.monoLabel)
            .padding(.horizontal, 9)
            .padding(.vertical, 4.5)
            .foregroundStyle(color)
            .liquidGlassCapsule(tint: color, interactive: false)
    }
}

// MARK: - OKX / Binance Dual Account Mode Switcher (Paper <-> Live ONLY)

struct IOSAccountModeStrip: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    var body: some View {
        IOSGlassGroup(spacing: 3) {
            HStack(spacing: 3) {
                ForEach(IOSAccountMode.allCases) { item in
                    let selected = item == mode
                    Button {
                        onSelect(item)
                    } label: {
                        HStack(spacing: 5) {
                            Circle()
                                .fill(selected ? IOSTheme.onAccent : item.accentColor.opacity(0.65))
                                .frame(width: 5.5, height: 5.5)
                            Text(item.shortLabel)
                                .font(.system(size: 11, weight: .heavy))
                        }
                        .padding(.horizontal, 11)
                        .padding(.vertical, 6)
                        .background(selected ? item.accentColor : Color.clear)
                        .foregroundStyle(selected ? IOSTheme.onAccent : IOSTheme.textSecondary)
                        .clipShape(Capsule())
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
                colors: [targetMode.accentColor.opacity(0.36), Color(hex: "04060A").opacity(0.92)],
                center: UnitPoint(x: 0.5, y: 0.42),
                startRadius: 16,
                endRadius: 360
            )
            .ignoresSafeArea()

            VStack(spacing: 16) {
                ZStack {
                    RoundedRectangle(cornerRadius: 24, style: .continuous)
                        .fill(targetMode.accentColor.opacity(0.18))
                        .frame(width: 78, height: 78)
                        .overlay(
                            RoundedRectangle(cornerRadius: 24, style: .continuous)
                                .stroke(
                                    LinearGradient(
                                        colors: [Color.white.opacity(0.5), targetMode.accentColor.opacity(0.4)],
                                        startPoint: .topLeading,
                                        endPoint: .bottomTrailing
                                    ),
                                    lineWidth: 1.2
                                )
                        )
                        .shadow(color: targetMode.accentColor.opacity(0.45), radius: 28, x: 0, y: 0)

                    ALVectorIcon(
                        kind: targetMode == .live ? .leverageBolt : .alphaHex,
                        size: 32,
                        lineWidth: 2.1,
                        color: targetMode.accentColor
                    )
                }

                VStack(spacing: 6) {
                    Text("切换至\(targetMode.displayName)")
                        .font(.system(size: 20, weight: .heavy, design: .rounded))
                        .foregroundStyle(IOSTheme.platinum)
                    Text(targetMode.codeLabel)
                        .font(.system(size: 11, weight: .heavy, design: .monospaced))
                        .tracking(2.0)
                        .foregroundStyle(targetMode.accentColor)
                    Text(targetMode.switchSubtitle)
                        .font(.system(size: 12.5))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 36)
                        .padding(.top, 4)
                }
            }
        }
        .transition(.opacity.combined(with: .scale(scale: 1.04)))
    }
}

// MARK: - Precision Quant Radial Gauge Ring (Apple Watch Ultra Style)

struct IOSRadialGaugeCard: View {
    let progress: Double // 0...1
    let valueText: String
    let title: String
    let subtitle: String
    let accent: Color

    var body: some View {
        VStack(spacing: 6) {
            ZStack {
                Circle()
                    .stroke(Color.white.opacity(0.09), lineWidth: 5)
                Circle()
                    .trim(from: 0, to: min(max(progress, 0.04), 1.0))
                    .stroke(
                        accent,
                        style: StrokeStyle(lineWidth: 5, lineCap: .round)
                    )
                    .rotationEffect(.degrees(-90))
                    .shadow(color: accent.opacity(0.45), radius: 6, x: 0, y: 0)
                Text(valueText)
                    .font(.system(size: 12, weight: .heavy, design: .monospaced))
                    .foregroundStyle(accent)
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            .frame(width: 56, height: 56)

            VStack(spacing: 2) {
                Text(title)
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(IOSTheme.text)
                    .lineLimit(1)
                Text(subtitle)
                    .font(.system(size: 9.5, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
        }
        .frame(maxWidth: .infinity)
        .liquidGlassCard(tint: accent.opacity(0.3), cornerRadius: 18, padding: 11)
    }
}

// MARK: - Live 60fps Strategy Heartbeat ECG Wave

struct IOSMiniECGWaveView: View {
    var color: Color = IOSTheme.bull
    var isRunning: Bool = true

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0, paused: !isRunning)) { timeline in
            Canvas { context, size in
                let phase = isRunning ? timeline.date.timeIntervalSinceReferenceDate * 36.0 : 0
                let midY = size.height * 0.52
                var path = Path()
                let w = max(1, Int(size.width))
                for xInt in 0..<w {
                    let x = CGFloat(xInt)
                    let t = (Double(xInt) + phase).truncatingRemainder(dividingBy: 46.0)
                    var y = midY
                    if isRunning {
                        if t > 14 && t < 18 {
                            y -= CGFloat((t - 14) * 2.1)
                        } else if t >= 18 && t < 22 {
                            y += CGFloat((t - 18) * 3.0 - 8.4)
                        } else if t >= 22 && t < 26 {
                            y = midY + CGFloat((26 - t) * 1.4)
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
                    style: StrokeStyle(lineWidth: 1.7, lineCap: .round, lineJoin: .round)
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
                            .shadow(color: .white.opacity(0.8), radius: 4)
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

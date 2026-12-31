import SwiftUI

// ObsidianPill is defined once in DesignSystem/IOSComponents.swift (typealias of IOSBadge).

// MARK: - Paper / Live Account Mode Strip (Matte HIG)

struct IOSAccountModeStrip: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    var body: some View {
        HStack(spacing: IOSSpacing.xs) {
            ForEach(IOSAccountMode.allCases) { item in
                let isActive = item == mode
                Button {
                    guard !isActive else { return }
                    onSelect(item)
                } label: {
                    HStack(spacing: IOSSpacing.xs) {
                        Circle()
                            .fill(isActive ? item.accentColor : IOSTheme.textMuted)
                            .frame(width: 6, height: 6)
                        Text(item.shortLabel)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(isActive ? IOSTheme.text : IOSTheme.textSecondary)
                        Text(item.codeLabel)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(isActive ? item.accentColor : IOSTheme.textMuted)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(
                        isActive ? IOSTheme.surfaceElevated : Color.clear,
                        in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                            .stroke(isActive ? item.accentColor.opacity(0.45) : Color.clear, lineWidth: 0.5)
                    )
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isActive ? [.isSelected] : [])
            }
        }
        .padding(IOSSpacing.xxs)
        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                .stroke(IOSTheme.hairline, lineWidth: 0.5)
        )
    }
}

// MARK: - Branded Mode Switch Curtain (Opaque Matte)

struct IOSModeSwitchCurtainView: View {
    let targetMode: IOSAccountMode

    var body: some View {
        ZStack {
            Color(hex: "07090D").ignoresSafeArea()
            VStack(spacing: IOSSpacing.md) {
                ZStack {
                    Circle()
                        .stroke(targetMode.accentColor.opacity(0.28), lineWidth: 1)
                        .frame(width: 88, height: 88)
                    Image(systemName: targetMode == .live ? "bolt.shield.fill" : "flask.fill")
                        .font(IOSTheme.title)
                        .foregroundStyle(targetMode.accentColor)
                }
                Text(targetMode.displayName)
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                Text(targetMode.switchSubtitle)
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, IOSSpacing.xl)
                IOSBadge(text: targetMode.codeLabel, color: targetMode.accentColor)
            }
        }
        .transition(.opacity)
    }
}

// MARK: - Radial Gauge (Integer Tokens)

struct IOSRadialGaugeCard: View {
    let progress: Double
    let valueText: String
    let title: String
    let subtitle: String
    let accent: Color

    private var clamped: CGFloat {
        CGFloat(min(1.0, max(0.0, progress)))
    }

    var body: some View {
        HStack(spacing: IOSSpacing.md) {
            ZStack {
                Circle()
                    .stroke(IOSTheme.surfaceElevated, lineWidth: 8)
                Circle()
                    .trim(from: 0, to: clamped)
                    .stroke(accent, style: StrokeStyle(lineWidth: 8, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text(valueText)
                    .font(IOSTheme.mono)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
            }
            .frame(width: 64, height: 64)

            VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                Text(title)
                    .font(IOSTheme.sectionTitle)
                    .foregroundStyle(IOSTheme.text)
                Text(subtitle)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer(minLength: 0)
        }
        .iosCard()
    }
}

struct IOSMiniECGWaveView: View {
    var color: Color = IOSTheme.bull
    var isRunning: Bool = true

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 20.0, paused: !isRunning)) { timeline in
            Canvas { context, size in
                let phase = timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 3.0) / 3.0
                var path = Path()
                let w = size.width
                let h = size.height
                let steps = 64
                for i in 0...steps {
                    let f = Double(i) / Double(steps)
                    let local = (f + phase).truncatingRemainder(dividingBy: 1.0)
                    let spike: Double
                    if abs(local - 0.3) < 0.03 {
                        spike = sin((local - 0.27) / 0.06 * .pi) * 0.42
                    } else {
                        spike = sin(f * .pi * 6) * 0.05
                    }
                    let point = CGPoint(x: f * w, y: h * 0.5 - spike * h)
                    if i == 0 { path.move(to: point) } else { path.addLine(to: point) }
                }
                context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: 1.5, lineCap: .round))
            }
        }
        .frame(height: 32)
        .accessibilityHidden(true)
    }
}

// MARK: - SL / TP Progress Bar (Fixed Risk Colors — Never Inverted)

struct IOSSLTPProgressBar: View {
    let entry: Double
    let current: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let side: String
    var upColor: Color = IOSTheme.bull

    private var normalizedProgress: Double? {
        guard let sl = stopLoss, let tp = takeProfit, sl != tp else { return nil }
        let isShort = side.lowercased() == "short" || side.lowercased() == "sell"
        let low = isShort ? tp : sl
        let high = isShort ? sl : tp
        guard high != low else { return nil }
        return min(1.0, max(0.0, (current - low) / (high - low)))
    }

    var body: some View {
        VStack(spacing: IOSSpacing.xxs) {
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(IOSTheme.surfaceElevated)
                        .frame(height: 6)
                    if let p = normalizedProgress {
                        Capsule()
                            .fill(
                                LinearGradient(
                                    colors: [IOSTheme.riskDanger, IOSTheme.warning, upColor],
                                    startPoint: .leading,
                                    endPoint: .trailing
                                )
                            )
                            .frame(width: max(8, geo.size.width * p), height: 6)
                        Circle()
                            .fill(IOSTheme.platinum)
                            .frame(width: 10, height: 10)
                            .overlay(Circle().stroke(IOSTheme.background, lineWidth: 1.5))
                            .position(x: max(5, min(geo.size.width - 5, geo.size.width * p)), y: geo.size.height / 2)
                    }
                }
            }
            .frame(height: 12)

            HStack {
                Text("SL \(stopLoss.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(IOSTheme.riskDanger)
                Spacer()
                Text("入场 \(IOSTheme.formatPrice(entry))")
                    .foregroundStyle(IOSTheme.textMuted)
                Spacer()
                Text("TP \(takeProfit.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(upColor)
            }
            .font(IOSTheme.monoLabel)
            .monospacedDigit()
        }
    }
}

// MARK: - Slide To Emergency Stop (Accessible Fail-safe Control)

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
            let maxDrag = max(0, geo.size.width - thumbSize - IOSSpacing.xs)
            ZStack(alignment: .leading) {
                Capsule()
                    .fill(IOSTheme.riskDanger.opacity(isLocked ? 0.18 : 0.1))
                    .overlay(Capsule().stroke(IOSTheme.riskDanger.opacity(0.45), lineWidth: 1))
                Text(isLocked ? "急停锁定已生效" : (isBusy ? "正在执行急停…" : "滑动触发全局急停"))
                    .font(IOSTheme.bodyStrong)
                    .foregroundStyle(isLocked ? IOSTheme.riskDanger : IOSTheme.textSecondary)
                    .frame(maxWidth: .infinity)

                ZStack {
                    Circle()
                        .fill(isLocked ? IOSTheme.textMuted : IOSTheme.riskDanger)
                    Image(systemName: isBusy ? "hourglass" : "hand.raised.fill")
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.onAccent)
                }
                .frame(width: thumbSize, height: thumbSize)
                .offset(x: IOSSpacing.xxs + min(maxDrag, max(0, dragOffset)))
                .gesture(
                    DragGesture(minimumDistance: 4)
                        .onChanged { value in
                            guard !isLocked, !isBusy else { return }
                            dragOffset = max(0, value.translation.width)
                        }
                        .onEnded { value in
                            guard !isLocked, !isBusy else {
                                resetThumb()
                                return
                            }
                            if value.translation.width >= maxDrag * 0.85 {
                                triggered = true
                                IOSHaptics.emergencyImpact()
                                onTrigger()
                            }
                            resetThumb()
                        }
                )
            }
        }
        .frame(height: trackHeight)
        .accessibilityLabel("全局急停滑块")
        .accessibilityValue(isLocked ? "已锁定" : "未触发")
        .accessibilityAction {
            guard !isLocked, !isBusy else { return }
            onTrigger()
        }
    }

    private func resetThumb() {
        withAnimation(.spring(response: 0.25, dampingFraction: 0.8)) {
            dragOffset = 0
            triggered = false
        }
    }
}

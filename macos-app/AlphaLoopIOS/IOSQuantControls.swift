import SwiftUI

// ObsidianPill is defined once in DesignSystem/IOSComponents.swift (typealias of IOSBadge).

// MARK: - Paper / Live Channel Switcher (Frosted Gaussian Pill + Spring Lens)

struct IOSAccountModeStrip: View {
    let mode: IOSAccountMode
    let onSelect: (IOSAccountMode) -> Void

    var body: some View {
        HStack(spacing: IOSSpacing.xxs) {
            ForEach(IOSAccountMode.allCases) { item in
                let isActive = item == mode
                Button {
                    guard !isActive else { return }
                    withAnimation(.spring(response: 0.28, dampingFraction: 0.82)) {
                        onSelect(item)
                    }
                } label: {
                    HStack(spacing: IOSSpacing.xs) {
                        Circle()
                            .fill(isActive ? item.accentColor : IOSTheme.textMuted.opacity(0.7))
                            .frame(width: 6, height: 6)
                        Text(item.shortLabel)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(isActive ? IOSTheme.text : IOSTheme.textSecondary)
                        Text(item.codeLabel)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(isActive ? item.accentColor : IOSTheme.textMuted)
                    }
                    .frame(maxWidth: .infinity, minHeight: 40)
                    .background(
                        isActive ? item.accentColor.opacity(0.14) : Color.clear,
                        in: Capsule()
                    )
                    .overlay(
                        Capsule()
                            .stroke(isActive ? item.accentColor.opacity(0.45) : Color.clear, lineWidth: 0.75)
                    )
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isActive ? [.isSelected] : [])
            }
        }
        .padding(IOSSpacing.xxs)
        .background(.ultraThinMaterial, in: Capsule())
        .overlay(
            Capsule()
                .stroke(
                    LinearGradient(
                        colors: [Color.white.opacity(0.22), Color.white.opacity(0.06)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 0.75
                )
        )
    }
}

// MARK: - Branded Mode Switch Curtain (Real Gaussian Blur Transition)

struct IOSModeSwitchCurtainView: View {
    let targetMode: IOSAccountMode

    var body: some View {
        ZStack {
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea()
            IOSTheme.background.opacity(0.72)
                .ignoresSafeArea()

            VStack(spacing: IOSSpacing.md) {
                ZStack {
                    Circle()
                        .fill(targetMode.accentColor.opacity(0.12))
                        .frame(width: 84, height: 84)
                    Circle()
                        .stroke(targetMode.accentColor.opacity(0.42), lineWidth: 1)
                        .frame(width: 84, height: 84)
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

// MARK: - Radial Gauge (Swiss Chronograph Segment)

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
                    .stroke(IOSTheme.surfaceElevated, lineWidth: 7)
                Circle()
                    .trim(from: 0, to: clamped)
                    .stroke(accent, style: StrokeStyle(lineWidth: 7, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text(valueText)
                    .font(IOSTheme.mono)
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
            }
            .frame(width: 62, height: 62)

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

// MARK: - Visual SL -> Entry -> Current -> TP Progress Track (Fixed Risk Semantics)

struct IOSSLTPProgressBar: View {
    let entry: Double
    let current: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let side: String
    var upColor: Color = IOSTheme.bull

    private var isShort: Bool {
        side.lowercased() == "short" || side.lowercased() == "sell"
    }

    private func normalized(_ price: Double) -> Double? {
        guard let sl = stopLoss, let tp = takeProfit, sl != tp else { return nil }
        let ratio = isShort ? (sl - price) / (sl - tp) : (price - sl) / (tp - sl)
        return min(0.96, max(0.04, ratio))
    }

    private var entryProgress: Double? { normalized(entry) }
    private var markProgress: Double? { normalized(current) }

    private var isInProfit: Bool {
        isShort ? (current <= entry) : (current >= entry)
    }

    var body: some View {
        VStack(spacing: 6) {
            GeometryReader { geo in
                let width = max(1, geo.size.width)
                let midY = geo.size.height / 2
                let entryX = width * (entryProgress ?? 0.35)
                let markX = width * (markProgress ?? entryProgress ?? 0.5)
                let dotColor = isInProfit ? upColor : IOSTheme.riskDanger

                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(Color.white.opacity(0.08))
                        .frame(height: 5)

                    if entryProgress != nil {
                        // Risk zone (SL -> Entry)
                        RoundedRectangle(cornerRadius: 3, style: .continuous)
                            .fill(IOSTheme.riskDanger.opacity(0.36))
                            .frame(width: max(4, entryX), height: 5)

                        // Profit zone (Entry -> TP)
                        RoundedRectangle(cornerRadius: 3, style: .continuous)
                            .fill(upColor.opacity(0.36))
                            .frame(width: max(4, width - entryX), height: 5)
                            .offset(x: entryX)

                        // Entry tick mark
                        RoundedRectangle(cornerRadius: 1, style: .continuous)
                            .fill(Color.white.opacity(0.65))
                            .frame(width: 2, height: 9)
                            .position(x: entryX, y: midY)
                    }

                    // Live mark price beacon
                    if markProgress != nil {
                        Circle()
                            .fill(dotColor)
                            .frame(width: 10, height: 10)
                            .overlay(Circle().stroke(IOSTheme.background, lineWidth: 2))
                            .shadow(color: dotColor.opacity(0.65), radius: 5, x: 0, y: 0)
                            .position(x: markX, y: midY)
                    }
                }
            }
            .frame(height: 12)

            HStack {
                Text("SL \(stopLoss.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(IOSTheme.textMuted)
                Spacer()
                Text("\(L10n.zh("现价", en: "Mark")) \(IOSTheme.formatPrice(current))")
                    .foregroundStyle(IOSTheme.text.opacity(0.82))
                Spacer()
                Text("TP \(takeProfit.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(IOSTheme.textMuted)
            }
            .font(IOSTheme.monoLabel)
            .monospacedDigit()
        }
    }
}

// MARK: - Slide To Emergency Stop (Frosted Track + Tactile Fill Sweep)

struct IOSSlideToEmergencyStopView: View {
    let isLocked: Bool
    let isBusy: Bool
    let onTrigger: () -> Void

    @State private var dragOffset: CGFloat = 0
    @State private var triggered = false

    private let thumbSize: CGFloat = 44
    private let trackHeight: CGFloat = 52

    var body: some View {
        GeometryReader { geo in
            let maxDrag = max(0, geo.size.width - thumbSize - IOSSpacing.xs)
            let clamped = min(maxDrag, max(0, dragOffset))

            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                    .fill(.ultraThinMaterial)
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                            .fill(IOSTheme.riskDanger.opacity(isLocked ? 0.16 : 0.08))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                            .stroke(IOSTheme.riskDanger.opacity(0.38), lineWidth: 0.75)
                    )

                // Expanding crimson fill sweep behind thumb
                RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                    .fill(IOSTheme.riskDanger.opacity(0.28))
                    .frame(width: thumbSize + IOSSpacing.xs + clamped)

                Text(isLocked ? "急停锁定已生效" : (isBusy ? "正在执行急停…" : "右滑触发全局急停"))
                    .font(IOSTheme.bodyStrong)
                    .foregroundStyle(isLocked ? IOSTheme.riskDanger : IOSTheme.text)
                    .frame(maxWidth: .infinity)

                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(isLocked ? IOSTheme.textMuted : IOSTheme.riskDanger)
                    Image(systemName: isBusy ? "hourglass" : "chevron.right.2")
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(Color.white)
                }
                .frame(width: thumbSize, height: thumbSize)
                .shadow(color: IOSTheme.riskDanger.opacity(0.35), radius: 8, x: 0, y: 2)
                .offset(x: IOSSpacing.xxs + clamped)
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
                            if value.translation.width >= maxDrag * 0.82 {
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

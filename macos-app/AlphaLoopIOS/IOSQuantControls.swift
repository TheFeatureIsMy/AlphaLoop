import SwiftUI

// MARK: - Branded Mode Switch Curtain (Clean Frosted Transition)

struct IOSModeSwitchCurtainView: View {
    let targetMode: IOSAccountMode

    var body: some View {
        ZStack {
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea()
            IOSTheme.background.opacity(0.68)
                .ignoresSafeArea()

            VStack(spacing: IOSSpacing.sm) {
                Image(systemName: targetMode == .live ? "bolt.shield.fill" : "flask.fill")
                    .font(.system(size: 32, weight: .medium))
                    .foregroundStyle(targetMode == .live ? IOSTheme.warning : IOSTheme.text)
                Text(targetMode.displayName)
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                Text(targetMode.switchSubtitle)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, IOSSpacing.xl)
            }
        }
        .transition(.opacity)
    }
}

// MARK: - Ultra-Slim 2.5pt Position Track (For Apple Stocks Hairline Rows)

struct IOSCompactPositionProgressBar: View {
    let entry: Double
    let current: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let side: String
    var upColor: Color = IOSTheme.bull

    private var isShort: Bool {
        side.lowercased() == "short" || side.lowercased() == "sell"
    }

    private var ratio: Double? {
        guard let sl = stopLoss, let tp = takeProfit, sl != tp else { return nil }
        let raw = isShort ? (sl - current) / (sl - tp) : (current - sl) / (tp - sl)
        return min(1.0, max(0.04, raw))
    }

    private var isInProfit: Bool {
        isShort ? (current <= entry) : (current >= entry)
    }

    var body: some View {
        if let ratio {
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(IOSTheme.surfaceElevated)
                    Capsule()
                        .fill(isInProfit ? upColor : IOSTheme.riskDanger)
                        .frame(width: max(4, geo.size.width * ratio))
                }
            }
            .frame(height: 2.5)
        }
    }
}

// MARK: - Detailed SL -> Entry -> Mark -> TP Track (For Position Detail)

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
        VStack(spacing: 8) {
            GeometryReader { geo in
                let width = max(1, geo.size.width)
                let midY = geo.size.height / 2
                let entryX = width * (entryProgress ?? 0.35)
                let markX = width * (markProgress ?? entryProgress ?? 0.5)
                let dotColor = isInProfit ? upColor : IOSTheme.riskDanger

                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(IOSTheme.surfaceElevated)
                        .frame(height: 4)

                    if entryProgress != nil {
                        RoundedRectangle(cornerRadius: 2, style: .continuous)
                            .fill(IOSTheme.riskDanger.opacity(0.32))
                            .frame(width: max(4, entryX), height: 4)

                        RoundedRectangle(cornerRadius: 2, style: .continuous)
                            .fill(upColor.opacity(0.36))
                            .frame(width: max(4, width - entryX), height: 4)
                            .offset(x: entryX)

                        RoundedRectangle(cornerRadius: 1, style: .continuous)
                            .fill(IOSTheme.text.opacity(0.6))
                            .frame(width: 1.5, height: 10)
                            .position(x: entryX, y: midY)
                    }

                    if markProgress != nil {
                        Circle()
                            .fill(dotColor)
                            .frame(width: 10, height: 10)
                            .overlay(Circle().stroke(IOSTheme.background, lineWidth: 2))
                            .position(x: markX, y: midY)
                    }
                }
            }
            .frame(height: 12)

            HStack {
                Text("SL \(stopLoss.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                Text("\(L10n.zh("现价", en: "Mark")) \(IOSTheme.formatPrice(current))")
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("TP \(takeProfit.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            .font(IOSTheme.monoLabel)
            .monospacedDigit()
        }
    }
}

// MARK: - Physical CoreHaptics Slide-to-Emergency-Stop Lever (Swiss Instrument Precision)

struct IOSSlideToEmergencyStopView: View {
    let isLocked: Bool
    let isBusy: Bool
    let onTrigger: () -> Void

    @State private var dragOffset: CGFloat = 0

    private let thumbSize: CGFloat = 46
    private let trackHeight: CGFloat = 54

    var body: some View {
        // A fixed-height host. GeometryReader as the inset's child proposes an unbounded height and can hang launch.
        Color.clear
            .frame(height: trackHeight)
            .overlay {
                GeometryReader { geo in
                    leverTrack(width: geo.size.width)
                }
            }
            .accessibilityLabel(L10n.zh("全局急停滑块", en: "Emergency stop slider"))
            .accessibilityValue(isLocked ? L10n.zh("已锁定", en: "Locked") : L10n.zh("未触发", en: "Idle"))
            .accessibilityAction {
                guard !isLocked, !isBusy else { return }
                onTrigger()
            }
    }

    private func leverTrack(width: CGFloat) -> some View {
        let maxDrag = max(1, width - thumbSize - 8)
        let clamped = min(maxDrag, max(0, dragOffset))
        let progress = Double(clamped / maxDrag)

        return ZStack(alignment: .leading) {
                Capsule()
                    .fill(IOSTheme.surface)
                Capsule()
                    .strokeBorder(IOSTheme.hairline, lineWidth: 0.5)

                Capsule()
                    .fill(IOSTheme.riskDanger.opacity(0.18 + progress * 0.55))
                    .frame(width: progress > 0.02 ? thumbSize + 8 + clamped : 0)

                Text(
                    isLocked
                        ? L10n.zh("熔断已锁定", en: "Halted")
                        : (isBusy ? L10n.zh("正在停机", en: "Stopping") : L10n.zh("滑动熔断", en: "Slide to halt"))
                )
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(isLocked || progress > 0.45 ? IOSTheme.riskDanger : IOSTheme.textSecondary)
                .frame(maxWidth: .infinity)
                .padding(.leading, thumbSize * 0.35)

                Circle()
                    .fill(isLocked ? IOSTheme.surfaceElevated : IOSTheme.primaryActionBg)
                    .frame(width: thumbSize, height: thumbSize)
                    .overlay(
                        Image(systemName: isBusy ? "hourglass" : (isLocked ? "lock.fill" : "chevron.right"))
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(isLocked ? IOSTheme.textMuted : IOSTheme.primaryActionFg)
                    )
                    .offset(x: 4 + clamped)
                    .gesture(
                        DragGesture(minimumDistance: 4)
                            .onChanged { value in
                                guard !isLocked, !isBusy else { return }
                                // Progressive physical resistance near the end of travel
                                let raw = max(0, value.translation.width)
                                let ratio = min(1.0, raw / maxDrag)
                                dragOffset = raw
                                IOSCoreHaptics.shared.leverTick(progress: Double(ratio))
                            }
                            .onEnded { value in
                                IOSCoreHaptics.shared.resetLever()
                                guard !isLocked, !isBusy else {
                                    resetThumb()
                                    return
                                }
                                if value.translation.width >= maxDrag * 0.82 {
                                    IOSCoreHaptics.shared.emergencyLatch()
                                    IOSHaptics.emergencyImpact()
                                    onTrigger()
                                }
                                resetThumb()
                            }
                    )
            }
    }

    private func resetThumb() {
        withAnimation(.spring(response: 0.28, dampingFraction: 0.78)) {
            dragOffset = 0
        }
    }
}

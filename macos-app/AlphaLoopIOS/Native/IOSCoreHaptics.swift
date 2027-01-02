import CoreHaptics
import Foundation
import UIKit

/// True CoreHaptics engine delivering Swiss-instrument tactile resistance:
/// - Progressive intensity & sharpness clicks while dragging the Emergency Stop lever
/// - Micro detent tick when scrubbing across Equity Curve data points
/// - Distinct heavy mechanical lock detent on emergency trigger
/// Gracefully falls back to UIImpactFeedbackGenerator on devices without CoreHaptics (e.g. Simulator).
@MainActor
final class IOSCoreHaptics {
    static let shared = IOSCoreHaptics()

    private var engine: CHHapticEngine?
    private let supportsHaptics: Bool
    private var lastDetentStep: Int = -1
    private let fallbackTick = UIImpactFeedbackGenerator(style: .rigid)
    private let fallbackHeavy = UIImpactFeedbackGenerator(style: .heavy)

    private init() {
        self.supportsHaptics = CHHapticEngine.capabilitiesForHardware().supportsHaptics
        prepareEngine()
    }

    func prepareEngine() {
        guard supportsHaptics, engine == nil else { return }
        do {
            let eng = try CHHapticEngine()
            eng.resetHandler = { [weak self] in
                Task { @MainActor in
                    try? self?.engine?.start()
                }
            }
            eng.stoppedHandler = { _ in }
            try eng.start()
            self.engine = eng
        } catch {
            self.engine = nil
        }
    }

    /// Fires progressive resistance ticks as a physical slider travels from 0.0 to 1.0.
    func leverTick(progress: Double) {
        let clamped = min(1.0, max(0.0, progress))
        let step = Int((clamped * 12.0).rounded(.down))
        guard step != lastDetentStep else { return }
        lastDetentStep = step

        let intensity = Float(0.32 + clamped * 0.68)
        let sharpness = Float(0.35 + clamped * 0.60)
        playTransient(intensity: intensity, sharpness: sharpness)
    }

    func resetLever() {
        lastDetentStep = -1
    }

    /// Crisp micro-tick as the user's finger scrubs across equity curve timestamps.
    func chartScrubTick() {
        playTransient(intensity: 0.38, sharpness: 0.72)
    }

    /// Double-impulse mechanical lock detent when emergency stop latches.
    func emergencyLatch() {
        guard supportsHaptics else {
            fallbackHeavy.impactOccurred(intensity: 1.0)
            return
        }
        prepareEngine()
        guard let engine else {
            fallbackHeavy.impactOccurred(intensity: 1.0)
            return
        }
        do {
            let events: [CHHapticEvent] = [
                CHHapticEvent(
                    eventType: .hapticTransient,
                    parameters: [
                        CHHapticEventParameter(parameterID: .hapticIntensity, value: 1.0),
                        CHHapticEventParameter(parameterID: .hapticSharpness, value: 0.85),
                    ],
                    relativeTime: 0
                ),
                CHHapticEvent(
                    eventType: .hapticContinuous,
                    parameters: [
                        CHHapticEventParameter(parameterID: .hapticIntensity, value: 0.85),
                        CHHapticEventParameter(parameterID: .hapticSharpness, value: 0.45),
                    ],
                    relativeTime: 0.06,
                    duration: 0.16
                ),
            ]
            let pattern = try CHHapticPattern(events: events, parameters: [])
            let player = try engine.makePlayer(with: pattern)
            try player.start(atTime: CHHapticTimeImmediate)
        } catch {
            fallbackHeavy.impactOccurred(intensity: 1.0)
        }
    }

    private func playTransient(intensity: Float, sharpness: Float) {
        guard supportsHaptics else {
            fallbackTick.impactOccurred(intensity: CGFloat(intensity))
            return
        }
        prepareEngine()
        guard let engine else {
            fallbackTick.impactOccurred(intensity: CGFloat(intensity))
            return
        }
        do {
            let event = CHHapticEvent(
                eventType: .hapticTransient,
                parameters: [
                    CHHapticEventParameter(parameterID: .hapticIntensity, value: intensity),
                    CHHapticEventParameter(parameterID: .hapticSharpness, value: sharpness),
                ],
                relativeTime: 0
            )
            let pattern = try CHHapticPattern(events: [event], parameters: [])
            let player = try engine.makePlayer(with: pattern)
            try player.start(atTime: CHHapticTimeImmediate)
        } catch {
            fallbackTick.impactOccurred(intensity: CGFloat(intensity))
        }
    }
}

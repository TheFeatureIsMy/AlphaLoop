import Foundation
import WidgetKit

/// Frame-0 disk snapshot cache + Home Screen Widget shared payload.
/// Hydrates synchronously on cold launch so the cockpit renders real telemetry at Frame 0 (0ms)
/// with zero spinner flash, then refreshes silently via SWR + WebSocket.
struct IOSWidgetCockpitSnapshot: Codable, Sendable {
    let accountMode: String
    let equity: Double
    let dailyPnl: Double
    let unrealizedPnl: Double
    let openPositions: Int
    let runningBots: Int
    let totalBots: Int
    let riskState: String
    let isLocked: Bool
    let topSymbol: String
    let updatedAt: Date
}

enum IOSFrameZeroStore {
    static let widgetSnapshotKey = "alphaloop.widget.cockpit.v1"

    private static var cacheDirectory: URL {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        let dir = base.appendingPathComponent("AlphaLoopFrameZero", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    static func save<T: Encodable>(_ value: T, key: String) {
        let safe = sanitize(key)
        let url = cacheDirectory.appendingPathComponent("\(safe).json")
        guard let data = try? JSONEncoder().encode(value) else { return }
        try? data.write(to: url, options: .atomic)
    }

    static func load<T: Decodable>(_ type: T.Type, key: String) -> T? {
        let safe = sanitize(key)
        let url = cacheDirectory.appendingPathComponent("\(safe).json")
        guard let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(T.self, from: data)
    }

    /// Publishes latest cockpit telemetry for Home Screen Widgets & triggers WidgetKit timeline reload.
    static func publishWidgetSnapshot(_ snapshot: IOSWidgetCockpitSnapshot) {
        guard let data = try? JSONEncoder().encode(snapshot) else { return }
        UserDefaults.standard.set(data, forKey: widgetSnapshotKey)
        if let shared = UserDefaults(suiteName: "group.com.alphaloop.ios") {
            shared.set(data, forKey: widgetSnapshotKey)
        }
        WidgetCenter.shared.reloadTimelines(ofKind: "AlphaLoopCockpitWidget")
    }

    private static func sanitize(_ key: String) -> String {
        key.replacingOccurrences(of: "[^a-zA-Z0-9._-]", with: "_", options: .regularExpression)
    }
}

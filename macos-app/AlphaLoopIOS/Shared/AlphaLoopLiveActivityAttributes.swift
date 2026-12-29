import ActivityKit
import Foundation

/// Shared Live Activity attributes compiled into both AlphaLoopIOS and AlphaLoopLiveActivity.
struct AlphaLoopTradingAttributes: ActivityAttributes {
    public struct ContentState: Codable, Hashable {
        var equity: Double
        var unrealizedPnl: Double
        var unrealizedPnlPct: Double
        var openPositions: Int
        var topSymbol: String
        var topSymbolPnlPct: Double
        var riskState: String
        var isLocked: Bool
        var updatedAt: Date
    }

    var accountMode: String
}

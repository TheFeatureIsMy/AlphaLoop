@preconcurrency import ActivityKit
import Foundation
import SwiftUI

/// Manages iOS Dynamic Island & Lock Screen Live Activities (`ActivityKit`).
/// Uses `nonisolated` helpers for ActivityKit calls so non-Sendable `Activity` instances
/// never cross actor isolation boundaries under Swift 6.2 / Xcode 26.
@MainActor
@Observable
final class IOSLiveActivityManager {
    var isActive: Bool = false
    var statusMessage: String?

    var areActivitiesEnabled: Bool {
        ActivityAuthorizationInfo().areActivitiesEnabled
    }

    init() {
        isActive = !Activity<AlphaLoopTradingAttributes>.activities.isEmpty
    }

    func startOrUpdate(
        accountMode: String,
        equity: Double,
        unrealizedPnl: Double,
        unrealizedPnlPct: Double,
        openPositions: Int,
        topSymbol: String,
        topSymbolPnlPct: Double,
        riskState: String,
        isLocked: Bool
    ) async {
        let state = AlphaLoopTradingAttributes.ContentState(
            equity: equity,
            unrealizedPnl: unrealizedPnl,
            unrealizedPnlPct: unrealizedPnlPct,
            openPositions: openPositions,
            topSymbol: topSymbol,
            topSymbolPnlPct: topSymbolPnlPct,
            riskState: riskState,
            isLocked: isLocked,
            updatedAt: Date()
        )

        if await Self.updateExistingActivity(state: state) {
            isActive = true
            statusMessage = "灵动岛实况已同步"
            return
        }

        guard areActivitiesEnabled else {
            isActive = false
            statusMessage = "请在 iPhone「设置 → AlphaLoop → 实时活动」中开启权限"
            return
        }

        do {
            try Self.requestNewActivity(accountMode: accountMode, state: state)
            isActive = true
            statusMessage = "灵动岛实时盯盘已开启"
            IOSHaptics.orderSuccess()
        } catch {
            isActive = false
            statusMessage = "灵动岛启动受限（需通配符或附带 Widget 描述文件签名扩展）：\(error.localizedDescription)"
        }
    }

    func updateIfRunning(
        equity: Double,
        unrealizedPnl: Double,
        unrealizedPnlPct: Double,
        openPositions: Int,
        topSymbol: String,
        topSymbolPnlPct: Double,
        riskState: String,
        isLocked: Bool
    ) async {
        let state = AlphaLoopTradingAttributes.ContentState(
            equity: equity,
            unrealizedPnl: unrealizedPnl,
            unrealizedPnlPct: unrealizedPnlPct,
            openPositions: openPositions,
            topSymbol: topSymbol,
            topSymbolPnlPct: topSymbolPnlPct,
            riskState: riskState,
            isLocked: isLocked,
            updatedAt: Date()
        )
        let updated = await Self.updateExistingActivity(state: state)
        isActive = updated
    }

    func stopAll() async {
        await Self.endAllActivities()
        isActive = false
        statusMessage = "灵动岛实况已关闭"
        IOSHaptics.lightTap()
    }

    // MARK: - Nonisolated ActivityKit Bridges (Swift 6.2 Safe)

    nonisolated private static func updateExistingActivity(state: AlphaLoopTradingAttributes.ContentState) async -> Bool {
        guard let existing = Activity<AlphaLoopTradingAttributes>.activities.first else {
            return false
        }
        await existing.update(ActivityContent(state: state, staleDate: Date().addingTimeInterval(600)))
        return true
    }

    nonisolated private static func requestNewActivity(
        accountMode: String,
        state: AlphaLoopTradingAttributes.ContentState
    ) throws {
        let attrs = AlphaLoopTradingAttributes(accountMode: accountMode)
        _ = try Activity.request(
            attributes: attrs,
            content: ActivityContent(state: state, staleDate: Date().addingTimeInterval(600)),
            pushType: nil
        )
    }

    nonisolated private static func endAllActivities() async {
        for activity in Activity<AlphaLoopTradingAttributes>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
    }
}

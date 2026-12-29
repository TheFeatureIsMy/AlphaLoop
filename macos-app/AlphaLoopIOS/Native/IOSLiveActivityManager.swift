import ActivityKit
import Foundation
import SwiftUI

/// Manages iOS Dynamic Island & Lock Screen Live Activities (`ActivityKit`).
@MainActor
@Observable
final class IOSLiveActivityManager {
    var isActive: Bool = false
    var statusMessage: String?

    private var currentActivity: Activity<AlphaLoopTradingAttributes>?

    var areActivitiesEnabled: Bool {
        ActivityAuthorizationInfo().areActivitiesEnabled
    }

    init() {
        if let existing = Activity<AlphaLoopTradingAttributes>.activities.first {
            currentActivity = existing
            isActive = true
        }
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

        if let existing = currentActivity ?? Activity<AlphaLoopTradingAttributes>.activities.first {
            currentActivity = existing
            await existing.update(ActivityContent(state: state, staleDate: Date().addingTimeInterval(600)))
            isActive = true
            statusMessage = "灵动岛实况已同步"
            return
        }

        guard areActivitiesEnabled else {
            isActive = false
            statusMessage = "请在 iPhone「设置 → AlphaLoop → 实时活动」中开启权限"
            return
        }

        let attrs = AlphaLoopTradingAttributes(accountMode: accountMode)
        do {
            let activity = try Activity.request(
                attributes: attrs,
                content: ActivityContent(state: state, staleDate: Date().addingTimeInterval(600)),
                pushType: nil
            )
            currentActivity = activity
            isActive = true
            statusMessage = "灵动岛实时盯盘已开启"
            IOSHaptics.orderSuccess()
        } catch {
            isActive = false
            // Graceful guidance when signed with a single-AppID profile without Widget Extension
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
        guard let existing = currentActivity ?? Activity<AlphaLoopTradingAttributes>.activities.first else {
            isActive = false
            return
        }
        currentActivity = existing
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
        await existing.update(ActivityContent(state: state, staleDate: Date().addingTimeInterval(600)))
        isActive = true
    }

    func stopAll() async {
        for activity in Activity<AlphaLoopTradingAttributes>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        currentActivity = nil
        isActive = false
        statusMessage = "灵动岛实况已关闭"
        IOSHaptics.lightTap()
    }
}

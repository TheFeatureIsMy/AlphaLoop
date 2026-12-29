import AppIntents
import Foundation

// MARK: - Siri & iOS Shortcuts Intents (Zero Extra Entitlements Required)

struct CheckPortfolioPulseIntent: AppIntent {
    static var title: LocalizedStringResource = "查看 AlphaLoop 账户态势"
    static var description = IntentDescription("通过 Siri 或快捷指令立即查询当前总权益、浮动盈亏与风控状态。")
    static var openAppWhenRun: Bool = false

    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard KeychainService.accessToken != nil else {
            return .result(dialog: "请先打开 AlphaLoop 登录账户。")
        }
        let client = LiveNetworkClient(baseURL: IOSConfig.apiBaseURL)
        let api = IOSMobileAPI(client: client)
        do {
            let acc = try await api.getPaperAccount()
            let equity = IOSTheme.formatUSD(acc.equity)
            let pnl = IOSTheme.formatUSD(acc.unrealizedPnl, signed: true)
            return .result(dialog: "AlphaLoop 模拟账本总权益 \(equity)，当前浮动盈亏 \(pnl)，活跃持仓 \(acc.openCount) 笔。")
        } catch {
            if let data = UserDefaults.standard.data(forKey: "ios.pulseCacheSnapshot.v1"),
               let snap = try? JSONDecoder().decode(IOSPulseCacheSnapshot.self, from: data) {
                let equity = IOSTheme.formatUSD(snap.equity)
                return .result(dialog: "当前离线，最近缓存权益为 \(equity)，持仓 \(snap.openPositionsCount) 笔，风控状态 \(snap.riskState)。")
            }
            return .result(dialog: "暂时无法连接 AlphaLoop 服务端，请检查网络。")
        }
    }
}

struct LockTradingEntriesIntent: AppIntent {
    static var title: LocalizedStringResource = "AlphaLoop 禁止新开仓"
    static var description = IntentDescription("通过 Siri 或 iPhone 操作按钮一键启用持久化风控锁仓，拦截所有新开仓。")
    static var openAppWhenRun: Bool = false

    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard KeychainService.accessToken != nil else {
            return .result(dialog: "请先打开 AlphaLoop 登录账户。")
        }
        let client = LiveNetworkClient(baseURL: IOSConfig.apiBaseURL)
        do {
            _ = try await APIRiskBFF(client: client).blockNewEntries(reason: "ios_siri_shortcut")
            return .result(dialog: "已为 AlphaLoop 启用持久化禁止新开仓，所有新入场已被拦截。")
        } catch {
            return .result(dialog: "启用风控锁仓失败：\(error.localizedDescription)")
        }
    }
}

struct OpenQuickOrderIntent: AppIntent {
    static var title: LocalizedStringResource = "打开 AlphaLoop 快捷下单"
    static var description = IntentDescription("直接打开 AlphaLoop 并弹出 R-Multiple 快捷下单面板。")
    static var openAppWhenRun: Bool = true

    @MainActor
    func perform() async throws -> some IntentResult {
        if let url = URL(string: "alphaloop://order?symbol=BTC/USDT&side=buy") {
            IOSQuickActionsDelegate.pendingDeepLink = url
            IOSQuickActionsDelegate.onShortcutURL?(url)
        }
        return .result()
    }
}

struct AlphaLoopAppShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: CheckPortfolioPulseIntent(),
            phrases: [
                "用 \(.applicationName) 查看账户盈亏",
                "查询 \(.applicationName) 态势",
                "Check \(.applicationName) portfolio",
            ],
            shortTitle: "账户态势",
            systemImageName: "waveform.path.ecg"
        )
        AppShortcut(
            intent: LockTradingEntriesIntent(),
            phrases: [
                "用 \(.applicationName) 禁止新开仓",
                "\(.applicationName) 紧急锁仓",
                "Lock \(.applicationName) trading",
            ],
            shortTitle: "禁止新开仓",
            systemImageName: "shield.lefthalf.filled"
        )
        AppShortcut(
            intent: OpenQuickOrderIntent(),
            phrases: [
                "用 \(.applicationName) 快捷下单",
                "Open \(.applicationName) quick order",
            ],
            shortTitle: "快捷下单",
            systemImageName: "bolt.fill"
        )
    }
}

import Foundation

extension L10n {
    enum IOS {
        nonisolated static var tabPulse: String { L10n.zh("态势", en: "Pulse") }
        nonisolated static var tabStrategies: String { L10n.zh("策略实况", en: "Bots") }
        nonisolated static var tabOpportunities: String { L10n.zh("机会", en: "Discover") }
        nonisolated static var tabShield: String { L10n.zh("风控", en: "Shield") }

        nonisolated static var settings: String { L10n.zh("设置", en: "Settings") }
        nonisolated static var close: String { L10n.zh("关闭", en: "Close") }
        nonisolated static var cancel: String { L10n.zh("取消", en: "Cancel") }
        nonisolated static var save: String { L10n.zh("保存", en: "Save") }
        nonisolated static var done: String { L10n.zh("完成", en: "Done") }
        nonisolated static var retry: String { L10n.zh("重试", en: "Retry") }
        nonisolated static var delete: String { L10n.zh("删除", en: "Delete") }
        nonisolated static var confirm: String { L10n.zh("确认", en: "Confirm") }
        nonisolated static var loading: String { L10n.zh("加载中…", en: "Loading…") }
        nonisolated static var refresh: String { L10n.zh("刷新", en: "Refresh") }
        nonisolated static var viewAll: String { L10n.zh("查看全部", en: "View All") }

        // MARK: Common Labels

        nonisolated static var add: String { L10n.zh("添加", en: "Add") }
        nonisolated static var create: String { L10n.zh("创建", en: "Create") }
        nonisolated static var all: String { L10n.zh("全部", en: "All") }
        nonisolated static var none: String { L10n.zh("暂无", en: "None") }
        nonisolated static var status: String { L10n.zh("状态", en: "Status") }
        nonisolated static var actions: String { L10n.zh("操作", en: "Actions") }
        nonisolated static var details: String { L10n.zh("详情", en: "Details") }
        nonisolated static var source: String { L10n.zh("来源", en: "Source") }
        nonisolated static var time: String { L10n.zh("时间", en: "Time") }
        nonisolated static var note: String { L10n.zh("备注", en: "Note") }
        nonisolated static var notes: String { L10n.zh("复盘笔记", en: "Notes") }
        nonisolated static var market: String { L10n.zh("市场", en: "Market") }
        nonisolated static var price: String { L10n.zh("价格", en: "Price") }
        nonisolated static var side: String { L10n.zh("方向", en: "Side") }
        nonisolated static var value: String { L10n.zh("数值", en: "Value") }
        nonisolated static var share: String { L10n.zh("分享", en: "Share") }
        nonisolated static var apply: String { L10n.zh("应用", en: "Apply") }
        nonisolated static var enabled: String { L10n.zh("已启用", en: "Enabled") }
        nonisolated static var disabled: String { L10n.zh("已停用", en: "Disabled") }

        // MARK: Modes & Accounts

        nonisolated static var modePaper: String { L10n.zh("模拟盘", en: "Paper") }
        nonisolated static var modeLive: String { L10n.zh("实盘", en: "Live") }
        nonisolated static var paperAccount: String { L10n.zh("模拟量化盘", en: "Paper Quant Account") }
        nonisolated static var liveAccount: String { L10n.zh("实盘券商账户", en: "Live Broker Account") }
        nonisolated static var brokerChannel: String { L10n.zh("券商通道", en: "Broker Channel") }
        nonisolated static var brokerMode: String { L10n.zh("券商模式", en: "Broker Mode") }
        nonisolated static var switchToLive: String { L10n.zh("切换至实盘通道", en: "Switch to Live") }
        nonisolated static var switchToPaper: String { L10n.zh("切换至模拟盘", en: "Switch to Paper") }

        // MARK: Profile & Settings

        nonisolated static var blockNewEntries: String { L10n.zh("禁止新开仓", en: "Block New Entries") }
        nonisolated static var unblockWithFaceID: String { L10n.zh("Face ID 解除禁止新开仓", en: "Unblock with Face ID") }
        nonisolated static var accountAndTenant: String { L10n.zh("账户与租户", en: "Account & Tenant") }
        nonisolated static var iosNativeCapabilities: String { L10n.zh("iOS 原生能力", en: "iOS Native Capabilities") }
        nonisolated static var unboundTenant: String { L10n.zh("未绑定租户", en: "No tenant bound") }

        // MARK: Pulse & Positions

        nonisolated static var openPositions: String { L10n.zh("当前持仓", en: "Open Positions") }
        nonisolated static var pendingOrders: String { L10n.zh("挂单与待成交", en: "Open Orders") }
        nonisolated static var positionDetail: String { L10n.zh("持仓详情", en: "Position Detail") }
        nonisolated static var entryPrice: String { L10n.zh("开仓均价", en: "Entry") }
        nonisolated static var currentPrice: String { L10n.zh("最新价格", en: "Mark Price") }
        nonisolated static var quantity: String { L10n.zh("数量", en: "Qty") }
        nonisolated static var unrealizedPnl: String { L10n.zh("浮动盈亏", en: "Unrealized PnL") }
        nonisolated static var realizedPnl: String { L10n.zh("已实现盈亏", en: "Realized PnL") }
        nonisolated static var accountEquity: String { L10n.zh("账户净值", en: "Account Equity") }
        nonisolated static var availableCash: String { L10n.zh("可用现金", en: "Available Cash") }
        nonisolated static var dailyPnl: String { L10n.zh("今日盈亏", en: "Daily PnL") }
        nonisolated static var totalPnl: String { L10n.zh("累计盈亏", en: "Total PnL") }
        nonisolated static var winRate: String { L10n.zh("胜率", en: "Win Rate") }
        nonisolated static var equityCurve: String { L10n.zh("资金曲线", en: "Equity Curve") }
        nonisolated static var positionValue: String { L10n.zh("持仓名义价值", en: "Position Value") }
        nonisolated static var leverage: String { L10n.zh("杠杆", en: "Leverage") }
        nonisolated static var liquidationPrice: String { L10n.zh("预估强平", en: "Liq. Price") }
        nonisolated static var marginMode: String { L10n.zh("保证金模式", en: "Margin Mode") }

        nonisolated static var closePosition: String { L10n.zh("平仓 / 减仓", en: "Close / Reduce") }
        nonisolated static var closePositionShort: String { L10n.zh("平仓", en: "Close") }
        nonisolated static var reduce: String { L10n.zh("减仓", en: "Reduce") }
        nonisolated static var cancelOrder: String { L10n.zh("撤销订单", en: "Cancel Order") }
        nonisolated static var cancelOrderShort: String { L10n.zh("撤单", en: "Cancel") }
        nonisolated static var confirmCloseTitle: String { L10n.zh("确认平仓", en: "Confirm Close") }
        nonisolated static var confirmCancelTitle: String { L10n.zh("确认撤单", en: "Confirm Cancel") }
        nonisolated static var closedSuccess: String { L10n.zh("已平仓", en: "Position closed") }
        nonisolated static var reduceSuccess: String { L10n.zh("已减仓", en: "Position reduced") }
        nonisolated static var cancelledSuccess: String { L10n.zh("已撤销挂单", en: "Order cancelled") }
        nonisolated static var quickFollow: String { L10n.zh("快捷跟单", en: "Quick Follow") }
        nonisolated static var liveActivity: String { L10n.zh("灵动岛实时盯盘", en: "Live Activity") }
        nonisolated static var offlineCachePrefix: String { L10n.zh("离线缓存", en: "Offline Cache") }
        nonisolated static var staleDataMessage: String { L10n.zh("数据可能不是最新", en: "Data may not be up to date") }

        // MARK: Strategies

        nonisolated static var runningBots: String { L10n.zh("运行中机器人", en: "Running Bots") }
        nonisolated static var recentRuns: String { L10n.zh("近期运行", en: "Recent Runs") }
        nonisolated static var runLedger: String { L10n.zh("运行账本事件", en: "Run Ledger") }
        nonisolated static var pause: String { L10n.zh("暂停", en: "Pause") }
        nonisolated static var resume: String { L10n.zh("恢复", en: "Resume") }
        nonisolated static var stopBot: String { L10n.zh("停止", en: "Stop") }
        nonisolated static var runNow: String { L10n.zh("立即运行", en: "Run Now") }
        nonisolated static var autoDiscover: String { L10n.zh("AI 自动发现策略", en: "AI Auto-Discover") }
        nonisolated static var emptyBotsTitle: String { L10n.zh("当前通道暂无策略机器人", en: "No Strategy Bots in This Channel") }
        nonisolated static var emptyBotsMessage: String { L10n.zh("严格按模拟/实盘通道隔离展示，绝不跨通道兜底。", en: "Strictly isolated by channel — no cross-mode fallback.") }
        nonisolated static var viewFullJournal: String { L10n.zh("查看完整交易复盘", en: "View Full Trading Journal") }
        nonisolated static var strategyReplay: String { L10n.zh("策略推演回放（示意）", en: "Strategy Replay (Illustrative)") }
        nonisolated static var replayDisclaimer: String { L10n.zh("示意回放 · 非实盘逐笔成交记录", en: "Illustrative replay · Not real trade fills") }

        // MARK: Opportunities, Signals, Radar, Alerts

        nonisolated static var segSignals: String { L10n.zh("信号", en: "Signals") }
        nonisolated static var segNews: String { L10n.zh("快讯", en: "News") }
        nonisolated static var segRadar: String { L10n.zh("雷达", en: "Radar") }
        nonisolated static var segAlerts: String { L10n.zh("提醒", en: "Alerts") }
        nonisolated static var newAlert: String { L10n.zh("新建提醒", en: "New Alert") }

        nonisolated static var long: String { L10n.zh("做多", en: "Long") }
        nonisolated static var short: String { L10n.zh("做空", en: "Short") }
        nonisolated static var follow: String { L10n.zh("跟单", en: "Follow") }
        nonisolated static var observePaper: String { L10n.zh("模拟观察", en: "Paper Observe") }
        nonisolated static var archive: String { L10n.zh("归档", en: "Archive") }
        nonisolated static var pushTicket: String { L10n.zh("推送挂单票", en: "Push Ticket") }

        nonisolated static var aiResearch: String { L10n.zh("AI 研判", en: "AI Research") }
        nonisolated static var launchResearch: String { L10n.zh("启动 AI 研判", en: "Launch AI Research") }
        nonisolated static var researchHorizon: String { L10n.zh("研判周期", en: "Horizon") }
        nonisolated static var horizonShort: String { L10n.zh("短线", en: "Short") }
        nonisolated static var horizonMedium: String { L10n.zh("中线", en: "Medium") }
        nonisolated static var horizonLong: String { L10n.zh("长线", en: "Long") }
        nonisolated static var researchRuns: String { L10n.zh("研判记录", en: "Research Runs") }
        nonisolated static var confidence: String { L10n.zh("置信度", en: "Confidence") }
        nonisolated static var pushDigest: String { L10n.zh("推送每日摘要", en: "Push Digest") }
        nonisolated static var signalDetail: String { L10n.zh("信号详情", en: "Signal Detail") }
        nonisolated static var signalThesis: String { L10n.zh("交易论点", en: "Thesis") }
        nonisolated static var signalReasoning: String { L10n.zh("推理依据", en: "Reasoning") }
        nonisolated static var triggerCondition: String { L10n.zh("触发条件", en: "Trigger Condition") }
        nonisolated static var currentState: String { L10n.zh("当前状态快照", en: "Current State") }
        nonisolated static var evidence: String { L10n.zh("证据链", en: "Evidence") }
        nonisolated static var lifecycle: String { L10n.zh("生命周期", en: "Lifecycle") }
        nonisolated static var riskLevel: String { L10n.zh("风险等级", en: "Risk Level") }
        nonisolated static var relatedSignals: String { L10n.zh("相关信号", en: "Related Signals") }

        nonisolated static var runScan: String { L10n.zh("立即扫描", en: "Run Scan") }
        nonisolated static var manipulationRadar: String { L10n.zh("操纵风险雷达", en: "Manipulation Radar") }
        nonisolated static var scannerSnapshot: String { L10n.zh("市场扫描快照", en: "Scanner Snapshot") }
        nonisolated static var breadth: String { L10n.zh("市场涨跌广度", en: "Market Breadth") }

        nonisolated static var alertCondition: String { L10n.zh("提醒条件", en: "Condition") }
        nonisolated static var threshold: String { L10n.zh("触发阈值", en: "Threshold") }
        nonisolated static var cooldownMinutes: String { L10n.zh("冷却分钟", en: "Cooldown (min)") }
        nonisolated static var priceAlert: String { L10n.zh("价格告警", en: "Price Alert") }
        nonisolated static var alertSaved: String { L10n.zh("已创建价格提醒", en: "Alert created") }

        nonisolated static var emptySignalsTitle: String { L10n.zh("暂无交易信号", en: "No Signals") }
        nonisolated static var emptyAlertsTitle: String { L10n.zh("暂无价格提醒", en: "No Alerts") }
        nonisolated static var emptyNewsTitle: String { L10n.zh("暂无 AI 快讯", en: "No News Digest") }
        nonisolated static var emptyRadarTitle: String { L10n.zh("暂无雷达命中", en: "No Radar Hits") }

        // MARK: Shield & Journal

        nonisolated static var riskGuards: String { L10n.zh("风控护栏", en: "Risk Guards") }
        nonisolated static var tradingJournal: String { L10n.zh("交易复盘", en: "Trading Journal") }
        nonisolated static var riskState: String { L10n.zh("风控状态", en: "Risk State") }
        nonisolated static var activeLocks: String { L10n.zh("生效锁仓", en: "Active Locks") }
        nonisolated static var emergencyLocked: String { L10n.zh("急停锁定已生效", en: "Emergency Lock Active") }
        nonisolated static var confirmEmergencyStop: String { L10n.zh("确认全局急停", en: "Confirm Emergency Stop") }
        nonisolated static var emergencyStopMessage: String { L10n.zh("将停止所有策略运行并锁定新开仓。该操作不会自动修改禁止新开仓开关以外的手动锁，需 Face ID 确认。", en: "Stops running strategies and locks trading via emergency service. Requires Face ID.") }
        nonisolated static var riskRules: String { L10n.zh("风控规则", en: "Risk Rules") }
        nonisolated static var dailyLossLimit: String { L10n.zh("日亏损上限", en: "Daily Loss Limit") }
        nonisolated static var weeklyLossLimit: String { L10n.zh("周亏损上限", en: "Weekly Loss Limit") }
        nonisolated static var maxDrawdown: String { L10n.zh("最大回撤上限", en: "Max Drawdown Limit") }
        nonisolated static var drawdown: String { L10n.zh("当前回撤", en: "Drawdown") }
        nonisolated static var consecutiveLosses: String { L10n.zh("连亏熔断次数", en: "Consecutive Losses") }
        nonisolated static var killSwitch: String { L10n.zh("熔断开关", en: "Kill Switch") }
        nonisolated static var totalTrades: String { L10n.zh("平仓笔数", en: "Closed Trades") }
        nonisolated static var reviewTag: String { L10n.zh("复盘标注", en: "Tag Trade") }
        nonisolated static var setupTag: String { L10n.zh("策略标签", en: "Setup Tag") }
        nonisolated static var mistakeTags: String { L10n.zh("错误标签", en: "Mistake Tags") }
        nonisolated static var emptyTradesTitle: String { L10n.zh("暂无已平仓复盘记录", en: "No Closed Trades Yet") }

        // MARK: Symbol & Follow

        nonisolated static var klineTitle: String { L10n.zh("K 线走势", en: "Candles") }
        nonisolated static var followSheetTitle: String { L10n.zh("量化跟单与风控定仓", en: "Quant Follow & Sizing") }
        nonisolated static var orderType: String { L10n.zh("订单类型", en: "Order Type") }
        nonisolated static var marketOrder: String { L10n.zh("市价", en: "Market") }
        nonisolated static var limitOrder: String { L10n.zh("限价", en: "Limit") }
        nonisolated static var riskPctLabel: String { L10n.zh("单笔风险 (R)", en: "Risk per Trade") }
        nonisolated static var stopLoss: String { L10n.zh("止损价", en: "Stop Loss") }
        nonisolated static var takeProfit: String { L10n.zh("止盈价", en: "Take Profit") }
        nonisolated static var placeOrder: String { L10n.zh("确认下单", en: "Place Order") }
        nonisolated static var confirmLiveOrder: String { L10n.zh("确认实盘下单", en: "Confirm Live Order") }
        nonisolated static var copyTicket: String { L10n.zh("复制挂单参数", en: "Copy Ticket") }
        nonisolated static var followSuccess: String { L10n.zh("下单已提交", en: "Order submitted") }
    }
}

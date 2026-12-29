import Foundation

// MARK: - Paper Account & Positions DTOs

struct IOSPaperAccountSummary: Decodable {
    let provider: String?
    let mode: String?
    let currency: String?
    let startingEquity: Double
    let equity: Double
    let cash: Double
    let buyingPower: Double
    let marginBuyingPower2x: Double?
    let dayTradeBuyingPower4x: Double?
    let usedMargin: Double
    let frozenMargin: Double
    let realizedPnl: Double
    let unrealizedPnl: Double
    let totalPnl: Double
    let openCount: Int
    let pendingCount: Int
    let closedCount: Int
    let winRatePct: Double?

    enum CodingKeys: String, CodingKey {
        case provider, mode, currency, equity, cash
        case startingEquity = "starting_equity"
        case buyingPower = "buying_power"
        case marginBuyingPower2x = "margin_buying_power_2x"
        case dayTradeBuyingPower4x = "day_trade_buying_power_4x"
        case usedMargin = "used_margin"
        case frozenMargin = "frozen_margin"
        case realizedPnl = "realized_pnl"
        case unrealizedPnl = "unrealized_pnl"
        case totalPnl = "total_pnl"
        case openCount = "open_count"
        case pendingCount = "pending_count"
        case closedCount = "closed_count"
        case winRatePct = "win_rate_pct"
    }
}

struct IOSPaperPositionsEnvelope: Decodable {
    let positions: [IOSPaperPositionItem]
    let total: Int?
}

struct IOSPaperPositionItem: Decodable, Identifiable {
    let id: String
    let signalId: String?
    let symbol: String
    let sourceType: String?
    let side: String
    let entryPrice: Double
    let currentPrice: Double
    let stopLoss: Double?
    let takeProfit: Double?
    let sizeUsdt: Double
    let status: String
    let exitPrice: Double?
    let exitReason: String?
    let pnlPct: Double
    let pnlUsdt: Double
    let openedAt: String?
    let closedAt: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, side, status
        case signalId = "signal_id"
        case sourceType = "source_type"
        case entryPrice = "entry_price"
        case currentPrice = "current_price"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case sizeUsdt = "size_usdt"
        case exitPrice = "exit_price"
        case exitReason = "exit_reason"
        case pnlPct = "pnl_pct"
        case pnlUsdt = "pnl_usdt"
        case openedAt = "opened_at"
        case closedAt = "closed_at"
    }
}

// MARK: - Signals, AI Research & Alerts DTOs

struct IOSMobileSignalItem: Decodable, Identifiable {
    let id: String
    let symbol: String
    let direction: String
    let status: String
    let score: Double?
    let confidence: Double?
    let sourceType: String?
    let timeframe: String?
    let thesis: String?
    let createdAt: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, direction, status, score, confidence, timeframe, thesis
        case sourceType = "source_type"
        case createdAt = "created_at"
    }
}

private struct IOSMobileSignalsWrapped: Decodable {
    let items: [IOSMobileSignalItem]?
    let signals: [IOSMobileSignalItem]?
}

struct IOSMobileResearchRun: Decodable, Identifiable {
    let id: Int
    let symbol: String
    let status: String
    let rating: String?
    let finalDecision: String?
    let provider: String?
    let model: String?
    let createdAt: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, status, rating, provider, model
        case finalDecision = "final_decision"
        case createdAt = "created_at"
    }
}

struct IOSMobileAlertsEnvelope: Decodable {
    let alerts: [IOSMobileAlertRule]
    let total: Int?
}

struct IOSMobileAlertRule: Decodable, Identifiable {
    let id: Int
    let symbol: String
    let conditionType: String
    let threshold: Double
    let enabled: Bool
    let triggerCount: Int
    let note: String?
    let channels: [String]?

    enum CodingKeys: String, CodingKey {
        case id, symbol, threshold, enabled, note, channels
        case conditionType = "condition_type"
        case triggerCount = "trigger_count"
    }
}

// MARK: - Managed Strategy Deployments & R-Multiple Sizer DTOs

struct IOSMobileDeploymentsEnvelope: Decodable {
    let deployments: [IOSMobileDeployment]
}

struct IOSMobileDeployment: Decodable, Identifiable {
    let id: Int
    let name: String
    let symbols: [String]
    let timeframe: String
    let brokerProvider: String
    let executionMode: String?
    let engineDriver: String?
    let status: String
    let capitalBudget: Double?
    let riskPerTradePct: Double?
    let stopLossPct: Double?
    let takeProfitPct: Double?
    let lastEvaluatedAt: String?
    let lastSignal: String?
    let lastError: String?
    let totalOrders: Int
    let realizedPnl: Double?

    enum CodingKeys: String, CodingKey {
        case id, name, symbols, timeframe, status
        case brokerProvider = "broker_provider"
        case executionMode = "execution_mode"
        case engineDriver = "engine_driver"
        case capitalBudget = "capital_budget"
        case riskPerTradePct = "risk_per_trade_pct"
        case stopLossPct = "stop_loss_pct"
        case takeProfitPct = "take_profit_pct"
        case lastEvaluatedAt = "last_evaluated_at"
        case lastSignal = "last_signal"
        case lastError = "last_error"
        case totalOrders = "total_orders"
        case realizedPnl = "realized_pnl"
    }
}

struct IOSStrategyRunItem: Decodable, Identifiable {
    let id: String
    let mode: String
    let status: String
    let createdAt: String?

    enum CodingKeys: String, CodingKey {
        case id, mode, status
        case createdAt = "created_at"
    }
}

struct IOSStrategyRunLedgerEvent: Decodable, Identifiable {
    let id: String
    let eventType: String
    let sourceSystem: String?
    let eventTime: String?

    enum CodingKeys: String, CodingKey {
        case id
        case eventType = "event_type"
        case sourceSystem = "source_system"
        case eventTime = "event_time"
    }
}

// MARK: - AI News Timeline & Digest DTOs

struct IOSHotspotsAIDigestResponse: Decodable {
    let digest: IOSNewsDigestBlock
    let timeline: [IOSNewsTimelineItem]
    let total: Int
    let activeSources: [String]?
    let state: String?
    let fetchedAt: String?

    enum CodingKeys: String, CodingKey {
        case digest, timeline, total, state
        case activeSources = "active_sources"
        case fetchedAt = "fetched_at"
    }
}

struct IOSNewsDigestBlock: Decodable {
    let headline: String
    let marketTone: String
    let bullishCount: Int
    let bearishCount: Int
    let totalAnalyzed: Int
    let generatedBy: String?
    let bullets: [IOSNewsDigestBullet]

    enum CodingKeys: String, CodingKey {
        case headline, bullets
        case marketTone = "market_tone"
        case bullishCount = "bullish_count"
        case bearishCount = "bearish_count"
        case totalAnalyzed = "total_analyzed"
        case generatedBy = "generated_by"
    }
}

struct IOSNewsDigestBullet: Decodable, Identifiable {
    var id: String { "\(theme)-\(summary.prefix(16))" }
    let theme: String
    let summary: String
    let sentiment: String
    let symbols: [String]
}

struct IOSNewsTimelineItem: Decodable, Identifiable {
    let id: String
    let source: String
    let author: String
    let title: String
    let url: String?
    let publishedAt: String
    let tickers: [String]
    let sentimentScore: Double
    let sentimentLabel: String
    let heatScore: Double
    let market: String?
    let aiTakeaway: String?

    enum CodingKeys: String, CodingKey {
        case id, source, author, title, url, tickers, market
        case publishedAt = "published_at"
        case sentimentScore = "sentiment_score"
        case sentimentLabel = "sentiment_label"
        case heatScore = "heat_score"
        case aiTakeaway = "ai_takeaway"
    }
}

// MARK: - Market Execution Capabilities & Order Ticket DTOs

struct IOSBrokerStatusEnvelope: Decodable {
    let marketCapabilities: [IOSMarketCapabilityItem]?

    enum CodingKeys: String, CodingKey {
        case marketCapabilities = "market_capabilities"
    }
}

struct IOSMarketCapabilityItem: Decodable, Identifiable {
    var id: String { marketId }
    let marketId: String
    let label: String
    let autoTradeSupported: Bool
    let hasAutoBroker: Bool
    let activeMode: String
    let modeLabel: String
    let currencySymbol: String?

    enum CodingKeys: String, CodingKey {
        case label
        case marketId = "market_id"
        case autoTradeSupported = "auto_trade_supported"
        case hasAutoBroker = "has_auto_broker"
        case activeMode = "active_mode"
        case modeLabel = "mode_label"
        case currencySymbol = "currency_symbol"
    }
}

struct IOSOrderTicketDispatchResponse: Decodable {
    let sent: Bool?
    let inboxRecorded: Bool?
    let ticket: IOSOrderTicketPayload?

    enum CodingKeys: String, CodingKey {
        case sent, ticket
        case inboxRecorded = "inbox_recorded"
    }
}

struct IOSOrderTicketPayload: Decodable {
    let symbol: String
    let marketLabel: String?
    let sideLabel: String?
    let limitPrice: Double?
    let referencePrice: Double?
    let stopLoss: Double?
    let takeProfit: Double?
    let qtyLabel: String?
    let currencySymbol: String?
    let estimatedAmount: Double?

    enum CodingKeys: String, CodingKey {
        case symbol
        case marketLabel = "market_label"
        case sideLabel = "side_label"
        case limitPrice = "limit_price"
        case referencePrice = "reference_price"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case qtyLabel = "qty_label"
        case currencySymbol = "currency_symbol"
        case estimatedAmount = "estimated_amount"
    }
}

struct IOSAutoDiscoverResponse: Decodable {
    let createdCount: Int?
    let paperOpened: Int?

    enum CodingKeys: String, CodingKey {
        case createdCount = "created_count"
        case paperOpened = "paper_opened"
    }
}

struct IOSPositionSizeResult: Decodable {
    let symbol: String
    let market: String
    let side: String
    let entryPrice: Double
    let stopLoss: Double
    let takeProfit: Double?
    let riskBudget: Double
    let stopDistancePct: Double
    let recommendedQty: Double
    let notionalValue: Double
    let equityUtilizationPct: Double
    let rewardRiskRatio: Double?
    let lotRule: String
    let warnings: [String]

    enum CodingKeys: String, CodingKey {
        case symbol, market, side, warnings
        case entryPrice = "entry_price"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case riskBudget = "risk_budget"
        case stopDistancePct = "stop_distance_pct"
        case recommendedQty = "recommended_qty"
        case notionalValue = "notional_value"
        case equityUtilizationPct = "equity_utilization_pct"
        case rewardRiskRatio = "reward_risk_ratio"
        case lotRule = "lot_rule"
    }
}

struct IOSBrokerOrderResult: Decodable {
    let orderId: String?
    let status: String?
    let provider: String?

    enum CodingKeys: String, CodingKey {
        case status, provider
        case orderId = "order_id"
    }
}

// MARK: - Journal & PnL Calendar DTOs

struct IOSJournalOverviewResponse: Decodable {
    let summary: IOSJournalSummary
    let equityCurve: [IOSJournalEquityPoint]
    let calendarPnl: [IOSJournalCalendarDay]
    let trades: [IOSJournalTradeItem]

    enum CodingKeys: String, CodingKey {
        case summary, trades
        case equityCurve = "equity_curve"
        case calendarPnl = "calendar_pnl"
    }
}

struct IOSJournalSummary: Decodable {
    let totalEquityUsd: Double
    let brokerEquityUsd: Double
    let paperEquityUsd: Double
    let dailyPnlUsd: Double
    let drawdownPct: Double
    let closedTrades: Int
    let winRatePct: Double
    let totalRealizedPnlUsd: Double

    enum CodingKeys: String, CodingKey {
        case totalEquityUsd = "total_equity_usd"
        case brokerEquityUsd = "broker_equity_usd"
        case paperEquityUsd = "paper_equity_usd"
        case dailyPnlUsd = "daily_pnl_usd"
        case drawdownPct = "drawdown_pct"
        case closedTrades = "closed_trades"
        case winRatePct = "win_rate_pct"
        case totalRealizedPnlUsd = "total_realized_pnl_usd"
    }
}

struct IOSJournalEquityPoint: Decodable, Identifiable {
    var id: String { date }
    let date: String
    let totalEquityUsd: Double
    let paperEquityUsd: Double
    let brokerEquityUsd: Double
    let dailyPnlUsd: Double
    let drawdownPct: Double

    enum CodingKeys: String, CodingKey {
        case date
        case totalEquityUsd = "total_equity_usd"
        case paperEquityUsd = "paper_equity_usd"
        case brokerEquityUsd = "broker_equity_usd"
        case dailyPnlUsd = "daily_pnl_usd"
        case drawdownPct = "drawdown_pct"
    }
}

struct IOSJournalCalendarDay: Decodable, Identifiable {
    var id: String { date }
    let date: String
    let pnlUsd: Double
    let trades: Int
    let wins: Int

    enum CodingKeys: String, CodingKey {
        case date, trades, wins
        case pnlUsd = "pnl_usd"
    }
}

struct IOSJournalTradeItem: Decodable, Identifiable {
    var id: String { tradeRef }
    let tradeRef: String
    let accountMode: String
    let symbol: String
    let side: String
    let entryPrice: Double
    let exitPrice: Double?
    let pnlUsd: Double
    let pnlPct: Double
    let rMultiple: Double?
    let setupTag: String?
    let mistakeTags: [String]
    let notes: String
    let closedAt: String?

    enum CodingKeys: String, CodingKey {
        case symbol, side, notes
        case tradeRef = "trade_ref"
        case accountMode = "account_mode"
        case entryPrice = "entry_price"
        case exitPrice = "exit_price"
        case pnlUsd = "pnl_usd"
        case pnlPct = "pnl_pct"
        case rMultiple = "r_multiple"
        case setupTag = "setup_tag"
        case mistakeTags = "mistake_tags"
        case closedAt = "closed_at"
    }
}

struct IOSGenericStatusResponse: Decodable {
    let status: String?
    let sent: Bool?
}

// MARK: - Market Candles, Ticker Tape, Whole-Market Scanner & Manipulation Radar DTOs

struct IOSCandlesEnvelope: Decodable {
    let symbol: String
    let timeframe: String
    let candles: [IOSCandleBar]
}

struct IOSCandleBar: Decodable, Identifiable, Hashable {
    var id: Int { time }
    let time: Int
    let open: Double
    let high: Double
    let low: Double
    let close: Double
    let volume: Double

    var date: Date { Date(timeIntervalSince1970: TimeInterval(time)) }
}

struct IOSMarketTapeEnvelope: Decodable {
    let state: String?
    let items: [IOSMarketTapeItem]
}

struct IOSMarketTapeItem: Decodable, Identifiable {
    var id: String { symbol }
    let symbol: String
    let last: Double?
    let changePct: Double?

    enum CodingKeys: String, CodingKey {
        case symbol, last
        case changePct = "change_pct"
    }
}

struct IOSScannerSnapshotResponse: Decodable {
    let marketId: String?
    let sourceMode: String?
    let totalPairs: Int?
    let l0EligiblePairs: Int?
    let breadth: IOSScannerBreadth?
    let items: [IOSScannerMarketItem]

    enum CodingKeys: String, CodingKey {
        case breadth, items
        case marketId = "market_id"
        case sourceMode = "source_mode"
        case totalPairs = "total_pairs"
        case l0EligiblePairs = "l0_eligible_pairs"
    }
}

struct IOSScannerBreadth: Decodable {
    let advancers: Int?
    let decliners: Int?
    let unchanged: Int?
    let advanceRatioPct: Double?

    enum CodingKeys: String, CodingKey {
        case advancers, decliners, unchanged
        case advanceRatioPct = "advance_ratio_pct"
    }
}

struct IOSScannerMarketItem: Decodable, Identifiable {
    var id: String { symbol }
    let symbol: String
    let name: String?
    let sector: String?
    let last: Double?
    let price: Double?
    let changePct24h: Double?
    let changePct: Double?
    let quoteVolume24h: Double?

    var effectivePrice: Double { last ?? price ?? 0 }
    var effectiveChangePct: Double { changePct24h ?? changePct ?? 0 }

    enum CodingKeys: String, CodingKey {
        case symbol, name, sector, last, price
        case changePct24h = "change_pct_24h"
        case changePct = "change_pct"
        case quoteVolume24h = "quote_volume_24h"
    }
}

struct IOSScannerScanResponse: Decodable {
    let presetId: String?
    let marketId: String?
    let hits: [IOSScannerHitItem]?

    enum CodingKeys: String, CodingKey {
        case hits
        case presetId = "preset_id"
        case marketId = "market_id"
    }
}

struct IOSScannerHitItem: Decodable, Identifiable {
    var id: String { "\(symbol)-\(score ?? 0)" }
    let symbol: String
    let score: Double?
    let last: Double?
    let price: Double?
    let changePct24h: Double?
    let reason: String?
    let summary: String?

    enum CodingKeys: String, CodingKey {
        case symbol, score, last, price, reason, summary
        case changePct24h = "change_pct_24h"
    }
}

struct IOSRadarOverviewResponse: Decodable {
    let activeCases: [IOSRadarCaseSummary]
    let totalActive: Int?
    let highRiskSymbols: [String]?

    enum CodingKeys: String, CodingKey {
        case activeCases = "active_cases"
        case totalActive = "total_active"
        case highRiskSymbols = "high_risk_symbols"
    }
}

struct IOSRadarCaseSummary: Decodable, Identifiable {
    let id: String
    let symbol: String
    let manipulationType: String
    let lifecycleStage: String
    let confidence: Double
    let tradingSignalAction: String?

    enum CodingKeys: String, CodingKey {
        case id, symbol, confidence
        case manipulationType = "manipulation_type"
        case lifecycleStage = "lifecycle_stage"
        case tradingSignalAction = "trading_signal_action"
    }
}

// MARK: - Unified Mobile API Facade

struct IOSMobileAPI {
    let client: LiveNetworkClient

    func getPaperAccount() async throws -> IOSPaperAccountSummary {
        try await client.get("/api/v2/brokers/paper/account")
    }

    func getPaperPositions(status: String? = nil, refresh: Bool = true) async throws -> [IOSPaperPositionItem] {
        var path = "/api/v2/signals/paper-positions?refresh=\(refresh ? "true" : "false")&limit=100"
        if let status { path += "&status=\(status)" }
        let env: IOSPaperPositionsEnvelope = try await client.get(path)
        return env.positions
    }

    func closePaperPosition(signalId: String) async throws {
        struct CloseBody: Encodable { let reason: String }
        let _: IOSGenericStatusResponse = try await client.post(
            "/api/v2/signals/\(signalId)/close-paper",
            body: CloseBody(reason: "ios_manual_close")
        )
    }

    func cancelBrokerOrder(provider: String, orderId: String) async throws {
        try await client.delete("/api/v2/brokers/orders/\(provider)/\(orderId)")
    }

    func getSignals(limit: Int = 30) async throws -> [IOSMobileSignalItem] {
        // Backend /api/v2/signals returns list[SignalSummary] directly; also tolerate wrapped envelopes.
        do {
            return try await client.get("/api/v2/signals?limit=\(limit)")
        } catch {
            let wrapped: IOSMobileSignalsWrapped = try await client.get("/api/v2/signals?limit=\(limit)")
            return wrapped.items ?? wrapped.signals ?? []
        }
    }

    func observePaperSignal(id: String, sizeUsdt: Double = 1000.0) async throws {
        struct Body: Encodable { let size_usdt: Double }
        let _: IOSGenericStatusResponse = try await client.post(
            "/api/v2/signals/\(id)/observe-paper",
            body: Body(size_usdt: sizeUsdt)
        )
    }

    func archiveSignal(id: String) async throws {
        let _: IOSGenericStatusResponse = try await client.post(
            "/api/v2/signals/\(id)/archive",
            body: [String: String]()
        )
    }

    func pushSignalOrderTicket(id: String) async throws {
        let _: IOSGenericStatusResponse = try await client.post(
            "/api/v2/signals/\(id)/push-order-ticket",
            body: [String: String]()
        )
    }

    func getResearchRuns(limit: Int = 20) async throws -> [IOSMobileResearchRun] {
        try await client.get("/api/ai-research/runs?limit=\(limit)")
    }

    func getAlerts() async throws -> [IOSMobileAlertRule] {
        let env: IOSMobileAlertsEnvelope = try await client.get("/api/v2/alerts-v2")
        return env.alerts
    }

    func createAlert(symbol: String, conditionType: String, threshold: Double, note: String) async throws -> IOSMobileAlertRule {
        struct Body: Encodable {
            let symbol: String
            let condition_type: String
            let threshold: Double
            let channels: [String]
            let note: String
            let cooldown_minutes: Int
        }
        return try await client.post(
            "/api/v2/alerts-v2",
            body: Body(
                symbol: symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased(),
                condition_type: conditionType,
                threshold: threshold,
                channels: ["inbox"],
                note: note,
                cooldown_minutes: 30
            )
        )
    }

    func toggleAlert(id: Int, enabled: Bool) async throws -> IOSMobileAlertRule {
        struct Body: Encodable { let enabled: Bool }
        return try await client.patch("/api/v2/alerts-v2/\(id)", body: Body(enabled: enabled))
    }

    func deleteAlert(id: Int) async throws {
        try await client.delete("/api/v2/alerts-v2/\(id)")
    }

    func getDeployments() async throws -> [IOSMobileDeployment] {
        let env: IOSMobileDeploymentsEnvelope = try await client.get("/api/v2/execution/deployments")
        return env.deployments
    }

    func controlDeployment(id: Int, action: String) async throws {
        let _: IOSGenericStatusResponse = try await client.post(
            "/api/v2/execution/deployments/\(id)/\(action)",
            body: [String: String]()
        )
    }

    func computePositionSize(
        symbol: String,
        side: String,
        entryPrice: Double,
        stopLoss: Double,
        takeProfit: Double?,
        accountEquity: Double,
        riskPct: Double
    ) async throws -> IOSPositionSizeResult {
        struct Body: Encodable {
            let symbol: String
            let side: String
            let entry_price: Double
            let stop_loss: Double
            let take_profit: Double?
            let account_equity: Double
            let risk_pct: Double
        }
        return try await client.post(
            "/api/v2/brokers/position-size",
            body: Body(
                symbol: symbol,
                side: side,
                entry_price: entryPrice,
                stop_loss: stopLoss,
                take_profit: takeProfit,
                account_equity: accountEquity,
                risk_pct: riskPct
            )
        )
    }

    func submitBrokerOrder(
        symbol: String,
        side: String,
        qty: Double,
        orderType: String,
        limitPrice: Double?,
        stopLoss: Double?,
        takeProfit: Double?,
        providerName: String?,
        leverage: Double? = nil,
        marginMode: String? = nil
    ) async throws -> IOSBrokerOrderResult {
        struct Body: Encodable {
            let symbol: String
            let side: String
            let qty: Double
            let order_type: String
            let limit_price: Double?
            let stop_loss: Double?
            let take_profit: Double?
            let provider_name: String?
            let leverage: Double?
            let margin_mode: String?
        }
        return try await client.post(
            "/api/v2/brokers/orders",
            body: Body(
                symbol: symbol,
                side: side,
                qty: qty,
                order_type: orderType,
                limit_price: limitPrice,
                stop_loss: stopLoss,
                take_profit: takeProfit,
                provider_name: providerName,
                leverage: leverage,
                margin_mode: marginMode
            )
        )
    }

    func getStrategyRuns(limit: Int = 20) async throws -> [IOSStrategyRunItem] {
        try await client.get("/api/v2/strategy-runs?limit=\(limit)")
    }

    func getStrategyRunLedger(runId: String, limit: Int = 25) async throws -> [IOSStrategyRunLedgerEvent] {
        try await client.get("/api/v2/strategy-runs/\(runId)/ledger?limit=\(limit)")
    }

    func getHotspotsAIDigest(symbol: String? = nil, limit: Int = 25) async throws -> IOSHotspotsAIDigestResponse {
        var path = "/api/v2/hotspots/ai-digest?limit=\(limit)"
        if let symbol, !symbol.isEmpty {
            let enc = symbol.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? symbol
            path += "&symbol=\(enc)"
        }
        return try await client.get(path)
    }

    func getBrokerStatus() async throws -> IOSBrokerStatusEnvelope {
        try await client.get("/api/v2/brokers/status")
    }

    func sendDailyOrderDigest(hours: Int = 24) async throws -> IOSGenericStatusResponse {
        struct Body: Encodable { let hours: Int }
        return try await client.post("/api/v2/brokers/signal-push/send-digest", body: Body(hours: hours))
    }

    func pushSignalOrderTicketDetailed(id: String) async throws -> IOSOrderTicketDispatchResponse {
        try await client.post("/api/v2/signals/\(id)/push-order-ticket", body: [String: String]())
    }

    func autoDiscoverOpportunities(market: String = "all", openPaper: Bool = false) async throws -> IOSAutoDiscoverResponse {
        struct Body: Encodable {
            let market: String
            let open_paper: Bool
            let max_signals: Int
        }
        return try await client.post(
            "/api/v2/signals/auto-discover",
            body: Body(market: market, open_paper: openPaper, max_signals: 6)
        )
    }

    func getJournalOverview(accountMode: String) async throws -> IOSJournalOverviewResponse {
        try await client.get("/api/v2/journal/overview?account_mode=\(accountMode)")
    }

    func upsertJournalTag(
        trade: IOSJournalTradeItem,
        setupTag: String?,
        mistakeTags: [String],
        notes: String
    ) async throws {
        struct Body: Encodable {
            let trade_ref: String
            let account_mode: String
            let symbol: String
            let side: String
            let entry_price: Double
            let exit_price: Double?
            let pnl_usd: Double
            let pnl_pct: Double
            let setup_tag: String?
            let mistake_tags: [String]
            let notes: String
        }
        let _: [String: AnyCodable] = try await client.post(
            "/api/v2/journal/entries",
            body: Body(
                trade_ref: trade.tradeRef,
                account_mode: trade.accountMode,
                symbol: trade.symbol,
                side: trade.side,
                entry_price: trade.entryPrice,
                exit_price: trade.exitPrice,
                pnl_usd: trade.pnlUsd,
                pnl_pct: trade.pnlPct,
                setup_tag: setupTag,
                mistake_tags: mistakeTags,
                notes: notes
            )
        )
    }

    // MARK: - Candles, Market Tape, Whole-Market Scanner, Radar & AI Research Launch

    func getCandles(symbol: String, timeframe: String = "15m", limit: Int = 120) async throws -> [IOSCandleBar] {
        let encoded = symbol.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? symbol
        let env: IOSCandlesEnvelope = try await client.get("/api/v2/trace/candles?symbol=\(encoded)&timeframe=\(timeframe)&limit=\(limit)")
        return env.candles
    }

    func getMarketTape() async throws -> [IOSMarketTapeItem] {
        let env: IOSMarketTapeEnvelope = try await client.get("/api/markets/tape")
        return env.items
    }

    func getScannerSnapshot(marketId: String = "crypto", limit: Int = 40) async throws -> IOSScannerSnapshotResponse {
        try await client.get("/api/v2/scanner/snapshot?market_id=\(marketId)&limit=\(limit)")
    }

    func runMarketScan(presetId: String, marketId: String) async throws -> [IOSScannerHitItem] {
        struct Body: Encodable {
            let preset_id: String
            let market_id: String
            let top_k: Int
            let auto_signal: Bool
        }
        let resp: IOSScannerScanResponse = try await client.post(
            "/api/v2/scanner/scan",
            body: Body(preset_id: presetId, market_id: marketId, top_k: 12, auto_signal: false)
        )
        return resp.hits ?? []
    }

    func getManipulationRadar() async throws -> IOSRadarOverviewResponse {
        try await client.get("/api/manipulation/radar")
    }

    func launchAIResearch(
        symbol: String,
        market: String,
        horizon: String = "medium",
        prompt: String? = nil
    ) async throws -> IOSMobileResearchRun {
        struct CreateBody: Encodable {
            let symbol: String
            let market: String
            let timeframe: String
            let analysis_date: String
            let research_mode: String
            let research_horizon: String
            let user_prompt: String?
        }
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        let created: IOSMobileResearchRun = try await client.post(
            "/api/ai-research/v2/runs",
            body: CreateBody(
                symbol: symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased(),
                market: market,
                timeframe: "1d",
                analysis_date: df.string(from: Date()),
                research_mode: "target_trading",
                research_horizon: horizon,
                user_prompt: prompt?.isEmpty == true ? nil : prompt
            )
        )
        // Kick off execution asynchronously (ignore timeout on long multi-agent runs)
        Task {
            let _: [String: AnyCodable]? = try? await client.post(
                "/api/ai-research/v2/runs/\(created.id)/execute",
                body: [String: String]()
            )
        }
        return created
    }
}

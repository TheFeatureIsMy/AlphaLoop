import Foundation

struct IOSBrokerAPI {
    let client: any NetworkClientProtocol

    private struct PositionSizeBody: Encodable {
        let symbol: String
        let side: String
        let entryPrice: Double
        let stopLoss: Double
        let takeProfit: Double?
        let accountEquity: Double
        let riskPct: Double
        let leverage: Double?

        enum CodingKeys: String, CodingKey {
            case symbol, side, leverage
            case entryPrice = "entry_price"
            case stopLoss = "stop_loss"
            case takeProfit = "take_profit"
            case accountEquity = "account_equity"
            case riskPct = "risk_pct"
        }
    }

    private struct DigestBody: Encodable {
        let hours: Int
    }

    func getPaperAccount() async throws -> IOSPaperAccountSummary {
        try await client.get("/api/v2/brokers/paper/account")
    }

    func getPaperPositions(status: String? = nil, refresh: Bool = false, limit: Int = 100) async throws -> [IOSPaperPositionItem] {
        let clampedLimit = min(200, max(1, limit))
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/signals/paper-positions",
            items: [
                URLQueryItem(name: "status", value: status),
                URLQueryItem(name: "refresh", value: refresh ? "true" : "false"),
                URLQueryItem(name: "limit", value: String(clampedLimit)),
            ]
        )
        let env: IOSPaperPositionsEnvelope = try await client.get(endpoint)
        return env.positions
    }

    func getBrokerOverview() async throws -> IOSBrokerOverviewResponse {
        try await client.get("/api/v2/brokers/overview")
    }

    func getBrokerStatus() async throws -> IOSBrokerStatusEnvelope {
        try await client.get("/api/v2/brokers/status")
    }

    @discardableResult
    func placeBrokerOrder(_ body: IOSBrokerOrderRequestBody) async throws -> IOSBrokerOrderResult {
        try await client.post("/api/v2/brokers/orders", body: body)
    }

    func getPositionSize(
        symbol: String,
        side: String,
        entryPrice: Double,
        stopLoss: Double,
        takeProfit: Double? = nil,
        accountEquity: Double,
        riskPct: Double,
        leverage: Double? = nil
    ) async throws -> IOSPositionSizeResult {
        let normalizedSide = (side.lowercased() == "short" || side.lowercased() == "sell") ? "sell" : "buy"
        let body = PositionSizeBody(
            symbol: symbol,
            side: normalizedSide,
            entryPrice: entryPrice,
            stopLoss: stopLoss,
            takeProfit: takeProfit,
            accountEquity: accountEquity,
            riskPct: min(25, max(0.1, riskPct)),
            leverage: leverage
        )
        return try await client.post("/api/v2/brokers/position-size", body: body)
    }

    func sendDailyDigest(hours: Int = 24) async throws -> IOSGenericStatusResponse {
        try await client.post("/api/v2/brokers/signal-push/send-digest", body: DigestBody(hours: min(168, max(1, hours))))
    }
}

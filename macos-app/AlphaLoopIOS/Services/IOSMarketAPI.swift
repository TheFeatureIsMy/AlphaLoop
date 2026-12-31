import Foundation

struct IOSMarketAPI {
    let client: any NetworkClientProtocol

    static let allowedTimeframes: Set<String> = ["1m", "5m", "15m", "30m", "1h", "4h", "12h", "1d"]

    private struct ScanBody: Encodable {
        let presetId: String
        let marketId: String
        let topK: Int
        let autoSignal: Bool

        enum CodingKeys: String, CodingKey {
            case presetId = "preset_id"
            case marketId = "market_id"
            case topK = "top_k"
            case autoSignal = "auto_signal"
        }
    }

    func getCandles(symbol: String, timeframe: String = "15m", limit: Int = 120) async throws -> [IOSCandleBar] {
        guard Self.allowedTimeframes.contains(timeframe) else {
            throw APIError.httpError(statusCode: 400, message: L10n.zh("不支持的 K 线周期：\(timeframe)", en: "Unsupported candle timeframe: \(timeframe)"))
        }
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/trace/candles",
            items: [
                URLQueryItem(name: "symbol", value: symbol),
                URLQueryItem(name: "timeframe", value: timeframe),
                URLQueryItem(name: "limit", value: String(min(500, max(60, limit)))),
            ]
        )
        let env: IOSCandlesEnvelope = try await client.get(endpoint)
        return env.candles
    }

    func getMarketTape() async throws -> IOSMarketTapeEnvelope {
        try await client.get("/api/markets/tape")
    }

    func getScannerSnapshot(marketId: String = "crypto", limit: Int = 30) async throws -> IOSScannerSnapshotResponse {
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/scanner/snapshot",
            items: [
                URLQueryItem(name: "market_id", value: marketId),
                URLQueryItem(name: "limit", value: String(min(200, max(1, limit)))),
            ]
        )
        return try await client.get(endpoint)
    }

    func runMarketScan(presetId: String = "volume_surge", marketId: String = "crypto", topK: Int = 12) async throws -> IOSScannerScanResponse {
        let body = ScanBody(
            presetId: presetId,
            marketId: marketId,
            topK: min(50, max(1, topK)),
            autoSignal: false
        )
        return try await client.post("/api/v2/scanner/scan", body: body)
    }

    func getRadar() async throws -> IOSRadarOverviewResponse {
        try await client.get("/api/v2/manipulation/radar")
    }

    func getNewsDigest(limit: Int = 25, symbol: String? = nil) async throws -> IOSHotspotsAIDigestResponse {
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/hotspots/ai-digest",
            items: [
                URLQueryItem(name: "limit", value: String(min(60, max(5, limit)))),
                URLQueryItem(name: "symbol", value: symbol),
            ]
        )
        return try await client.get(endpoint)
    }
}

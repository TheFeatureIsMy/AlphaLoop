import Foundation

struct IOSResearchAPI {
    let client: any NetworkClientProtocol

    private struct CreateV2Body: Encodable {
        let symbol: String
        let market: String
        let timeframe: String
        let analysisDate: String
        let researchMode: String
        let researchHorizon: String
        let userPrompt: String?

        enum CodingKeys: String, CodingKey {
            case symbol, market, timeframe
            case analysisDate = "analysis_date"
            case researchMode = "research_mode"
            case researchHorizon = "research_horizon"
            case userPrompt = "user_prompt"
        }
    }

    func getResearchRuns(limit: Int = 20) async throws -> [IOSResearchRunItem] {
        let endpoint = IOSAPIQuery.endpoint(
            "/api/ai-research/runs",
            items: [URLQueryItem(name: "limit", value: String(min(100, max(1, limit))))]
        )
        let box: IOSListEnvelope<IOSResearchRunItem> = try await client.get(endpoint)
        return box.items
    }

    static func normalizedHorizon(_ raw: String) -> String {
        switch raw.lowercased() {
        case "short", "intraday", "day": return "short"
        case "long", "position", "month": return "long"
        default: return "medium"
        }
    }

    @discardableResult
    func launchAIResearch(
        symbol: String,
        horizon: String = "medium",
        market: String? = nil,
        userPrompt: String? = nil,
        autoExecute: Bool = true
    ) async throws -> IOSResearchRunItem {
        let cleanSymbol = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !cleanSymbol.isEmpty else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("请输入研判标的代码", en: "Enter a symbol to research"))
        }
        let df = DateFormatter()
        df.locale = Locale(identifier: "en_US_POSIX")
        df.dateFormat = "yyyy-MM-dd"
        df.timeZone = TimeZone.current

        let cleanPrompt = userPrompt?.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = CreateV2Body(
            symbol: cleanSymbol,
            market: market ?? IOSMarketInference.researchMarket(for: cleanSymbol),
            timeframe: "1d",
            analysisDate: df.string(from: Date()),
            researchMode: "target_trading",
            researchHorizon: Self.normalizedHorizon(horizon),
            userPrompt: (cleanPrompt?.isEmpty == false) ? cleanPrompt : nil
        )
        let run: IOSResearchRunItem = try await client.post("/api/ai-research/v2/runs", body: body)
        if autoExecute {
            _ = try await executeResearchRun(id: run.id)
        }
        return run
    }

    /// POST /api/ai-research/v2/runs/{id}/execute?async_mode=true — async_mode is a Query param,
    /// endpoint takes NO request body, returns 202 {"accepted": true, ...}. Always awaited by callers.
    @discardableResult
    func executeResearchRun(id: Int) async throws -> IOSGenericStatusResponse {
        let base = "/api/ai-research/v2/runs/\(id)/execute"
        let endpoint = IOSAPIQuery.endpoint(base, items: [URLQueryItem(name: "async_mode", value: "true")])
        return try await client.post(endpoint, body: nil)
    }
}

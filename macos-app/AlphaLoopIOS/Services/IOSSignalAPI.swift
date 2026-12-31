import Foundation

struct IOSSignalAPI {
    let client: any NetworkClientProtocol

    private struct ObservePaperBody: Encodable {
        let sizeUsdt: Double
        let entryPrice: Double?

        enum CodingKeys: String, CodingKey {
            case sizeUsdt = "size_usdt"
            case entryPrice = "entry_price"
        }
    }

    private struct AutoDiscoverBody: Encodable {
        let market: String
        let openPaper: Bool
        let maxSignals: Int

        enum CodingKeys: String, CodingKey {
            case market
            case openPaper = "open_paper"
            case maxSignals = "max_signals"
        }
    }

    func getSignals(
        status: String? = nil,
        symbol: String? = nil,
        direction: String? = nil,
        sourceType: String? = nil,
        days: Int = 7,
        limit: Int = 50
    ) async throws -> [IOSSignalItem] {
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/signals",
            items: [
                URLQueryItem(name: "status", value: status),
                URLQueryItem(name: "symbol", value: symbol),
                URLQueryItem(name: "direction", value: direction),
                URLQueryItem(name: "source_type", value: sourceType),
                URLQueryItem(name: "days", value: String(min(90, max(1, days)))),
                URLQueryItem(name: "limit", value: String(min(200, max(1, limit)))),
            ]
        )
        let box: IOSListEnvelope<IOSSignalItem> = try await client.get(endpoint)
        return box.items
    }

    func getSignal(id: String) async throws -> IOSSignalItem {
        try await client.get("/api/v2/signals/\(IOSAPIQuery.pathSegment(id))")
    }

    @discardableResult
    func observePaper(id: String, sizeUsdt: Double = 1000, entryPrice: Double? = nil) async throws -> IOSSignalItem {
        let path = "/api/v2/signals/\(IOSAPIQuery.pathSegment(id))/observe-paper"
        return try await client.post(path, body: ObservePaperBody(sizeUsdt: sizeUsdt, entryPrice: entryPrice))
    }

    @discardableResult
    func archiveSignal(id: String) async throws -> IOSSignalItem {
        let path = "/api/v2/signals/\(IOSAPIQuery.pathSegment(id))/archive"
        return try await client.post(path, body: nil)
    }

    func pushOrderTicket(id: String) async throws -> IOSOrderTicketDispatchResponse {
        let path = "/api/v2/signals/\(IOSAPIQuery.pathSegment(id))/push-order-ticket"
        return try await client.post(path, body: [String: String]())
    }

    func autoDiscover(market: String = "crypto", openPaper: Bool = false, maxSignals: Int = 5) async throws -> IOSAutoDiscoverResponse {
        let body = AutoDiscoverBody(market: market, openPaper: openPaper, maxSignals: max(1, maxSignals))
        return try await client.post("/api/v2/signals/auto-discover", body: body)
    }
}

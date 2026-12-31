import Foundation

struct IOSJournalEntryUpsertBody: Encodable {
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
    }
}

struct IOSJournalAPI {
    let client: any NetworkClientProtocol

    func getOverview(accountMode: String = "paper") async throws -> IOSJournalOverviewResponse {
        let allowed: Set<String> = ["paper", "live"]
        let mode = allowed.contains(accountMode.lowercased()) ? accountMode.lowercased() : "paper"
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/journal/overview",
            items: [
                URLQueryItem(name: "account_mode", value: mode),
                URLQueryItem(name: "include_correlation", value: "false"),
            ]
        )
        return try await client.get(endpoint)
    }

    static func normalizeAccountMode(_ raw: String) -> String {
        switch raw.lowercased() {
        case "paper": return "paper"
        case "broker_demo", "demo": return "broker_demo"
        default: return "live"
        }
    }

    static func normalizeSide(_ raw: String) -> String {
        switch raw.lowercased() {
        case "buy", "long": return "long"
        case "sell", "short": return "short"
        default: return raw.lowercased()
        }
    }

    @discardableResult
    func upsertTag(
        trade: IOSJournalTradeItem,
        setupTag: String?,
        mistakeTags: [String],
        notes: String
    ) async throws -> [String: AnyCodable] {
        let cleanSetup = setupTag?.trimmingCharacters(in: .whitespacesAndNewlines)
        return try await upsertEntry(
            IOSJournalEntryUpsertBody(
                tradeRef: String(trade.tradeRef.prefix(96)),
                accountMode: Self.normalizeAccountMode(trade.accountMode),
                symbol: String(trade.symbol.prefix(32)),
                side: Self.normalizeSide(trade.side),
                entryPrice: trade.entryPrice,
                exitPrice: trade.exitPrice,
                pnlUsd: trade.pnlUsd,
                pnlPct: trade.pnlPct,
                rMultiple: trade.rMultiple,
                setupTag: (cleanSetup?.isEmpty == false) ? String(cleanSetup!.prefix(64)) : nil,
                mistakeTags: mistakeTags,
                notes: notes
            )
        )
    }

    @discardableResult
    func upsertEntry(_ body: IOSJournalEntryUpsertBody) async throws -> [String: AnyCodable] {
        try await client.post("/api/v2/journal/entries", body: body)
    }
}

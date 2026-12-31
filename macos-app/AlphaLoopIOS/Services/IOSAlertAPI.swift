import Foundation

struct IOSAlertAPI {
    let client: any NetworkClientProtocol

    private struct CreateBody: Encodable {
        let symbol: String
        let conditionType: String
        let threshold: Double
        let channels: [String]
        let note: String
        let cooldownMinutes: Int

        enum CodingKeys: String, CodingKey {
            case symbol, threshold, channels, note
            case conditionType = "condition_type"
            case cooldownMinutes = "cooldown_minutes"
        }
    }

    private struct UpdateEnabledBody: Encodable {
        let enabled: Bool
    }

    func getAlerts() async throws -> [IOSAlertRule] {
        let env: IOSAlertsEnvelope = try await client.get("/api/v2/alerts-v2")
        return env.alerts
    }

    @discardableResult
    func createAlert(
        symbol: String,
        conditionType: String,
        threshold: Double,
        note: String = "",
        channels: [String] = ["inbox"],
        cooldownMinutes: Int = 30
    ) async throws -> IOSAlertRule {
        let cleanSymbol = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !cleanSymbol.isEmpty, cleanSymbol.count <= 32 else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("请输入 1–32 位的交易对代码", en: "Enter a symbol between 1 and 32 characters"))
        }
        guard threshold.isFinite else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("阈值必须为有效数字", en: "Threshold must be a valid number"))
        }
        let cleanNote = String(note.trimmingCharacters(in: .whitespacesAndNewlines).prefix(256))
        let body = CreateBody(
            symbol: cleanSymbol,
            conditionType: conditionType,
            threshold: threshold,
            channels: channels.isEmpty ? ["inbox"] : channels,
            note: cleanNote,
            cooldownMinutes: min(1440, max(1, cooldownMinutes))
        )
        return try await client.post("/api/v2/alerts-v2", body: body)
    }

    @discardableResult
    func setAlertEnabled(id: Int, enabled: Bool) async throws -> IOSAlertRule {
        try await client.patch("/api/v2/alerts-v2/\(id)", body: UpdateEnabledBody(enabled: enabled))
    }

    func deleteAlert(id: Int) async throws {
        try await client.delete("/api/v2/alerts-v2/\(id)")
    }
}

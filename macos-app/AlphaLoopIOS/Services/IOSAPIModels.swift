import Foundation

// MARK: - Tolerant JSON Decoding Helpers

enum IOSDecoding {
    static func double<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) -> Double? {
        if let v = try? c.decodeIfPresent(Double.self, forKey: key), v.isFinite { return v }
        if let i = try? c.decodeIfPresent(Int.self, forKey: key) { return Double(i) }
        if let s = try? c.decodeIfPresent(String.self, forKey: key) {
            return Double(s.trimmingCharacters(in: .whitespacesAndNewlines)).flatMap { $0.isFinite ? $0 : nil }
        }
        return nil
    }

    static func int<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) -> Int? {
        if let i = try? c.decodeIfPresent(Int.self, forKey: key) { return i }
        if let d = try? c.decodeIfPresent(Double.self, forKey: key), d.isFinite { return Int(d) }
        if let s = try? c.decodeIfPresent(String.self, forKey: key) { return Int(s.trimmingCharacters(in: .whitespacesAndNewlines)) }
        return nil
    }

    static func string<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) -> String? {
        if let s = try? c.decodeIfPresent(String.self, forKey: key) { return s }
        if let i = try? c.decodeIfPresent(Int.self, forKey: key) { return String(i) }
        if let d = try? c.decodeIfPresent(Double.self, forKey: key) { return String(d) }
        if let b = try? c.decodeIfPresent(Bool.self, forKey: key) { return b ? "true" : "false" }
        return nil
    }

    static func strings<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) -> [String]? {
        if let arr = try? c.decodeIfPresent([String].self, forKey: key) { return arr }
        if let raw = try? c.decodeIfPresent(String.self, forKey: key) {
            let parts = raw.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            return parts.isEmpty ? [] : parts
        }
        return nil
    }

    static func doubleValue(from any: Any?) -> Double? {
        switch any {
        case let v as Double where v.isFinite: return v
        case let v as Float where v.isFinite: return Double(v)
        case let v as Int: return Double(v)
        case let v as String: return Double(v.trimmingCharacters(in: .whitespaces)).flatMap { $0.isFinite ? $0 : nil }
        default: return nil
        }
    }

    static func shortText(for value: Any, maxLength: Int = 160) -> String {
        let raw: String
        switch value {
        case let s as String:
            raw = s
        case let d as Double:
            raw = d.rounded() == d && abs(d) < 1e15 ? String(Int(d)) : String(format: "%.4f", d)
        case let f as Float:
            raw = String(format: "%.4f", f)
        case let i as Int:
            raw = String(i)
        case let b as Bool:
            raw = b ? "true" : "false"
        default:
            raw = String(describing: value)
        }
        let trimmed = raw.replacingOccurrences(of: "\n", with: " ")
        return trimmed.count > maxLength ? String(trimmed.prefix(maxLength)) + "…" : trimmed
    }
}

struct IOSDynamicCodingKey: CodingKey {
    let stringValue: String
    let intValue: Int?
    init(stringValue: String) { self.stringValue = stringValue; self.intValue = nil }
    init?(intValue: Int) { self.stringValue = String(intValue); self.intValue = intValue }
    init(_ s: String) { self.init(stringValue: s) }
}

/// Decodes a list whether the server returns a bare JSON array or a dictionary wrapper
/// (`items`, `signals`, `deployments`, `runs`, `events`, `alerts`, `positions`, `data`).
struct IOSListEnvelope<Element: Decodable>: Decodable {
    let items: [Element]

    init(from decoder: Decoder) throws {
        if let arr = try? [Element](from: decoder) {
            items = arr
            return
        }
        guard let container = try? decoder.container(keyedBy: IOSDynamicCodingKey.self) else {
            items = []
            return
        }
        var found: [Element] = []
        for keyName in ["items", "results", "signals", "deployments", "runs", "events", "alerts", "positions", "data"] {
            if let arr = try? container.decodeIfPresent([Element].self, forKey: IOSDynamicCodingKey(keyName)) {
                found = arr
                break
            }
        }
        items = found
    }
}

private func summarizePayload(_ dict: [String: AnyCodable]?) -> String {
    guard let dict, !dict.isEmpty else { return "" }
    for preferred in ["summary", "text", "title", "message", "reason", "content"] {
        if let val = dict[preferred]?.value {
            let text = IOSDecoding.shortText(for: val, maxLength: 400)
            if !text.isEmpty { return text }
        }
    }
    let pairs = dict.sorted { $0.key < $1.key }.prefix(5).map { "\($0.key): \(IOSDecoding.shortText(for: $0.value.value, maxLength: 60))" }
    return pairs.joined(separator: " · ")
}

// MARK: - Paper Account & Positions

struct IOSPaperAccountSummary: Codable, Equatable {
    var provider: String? = nil
    var mode: String? = nil
    var currency: String? = nil
    var startingEquity: Double = 0
    var equity: Double = 0
    var cash: Double = 0
    var buyingPower: Double = 0
    var marginBuyingPower2x: Double? = nil
    var dayTradeBuyingPower4x: Double? = nil
    var usedMargin: Double = 0
    var frozenMargin: Double = 0
    var realizedPnl: Double = 0
    var unrealizedPnl: Double = 0
    var totalPnl: Double = 0
    var openCount: Int = 0
    var pendingCount: Int = 0
    var closedCount: Int = 0
    var winRatePct: Double? = nil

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

extension IOSPaperAccountSummary {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            provider: try c.decodeIfPresent(String.self, forKey: .provider),
            mode: try c.decodeIfPresent(String.self, forKey: .mode),
            currency: try c.decodeIfPresent(String.self, forKey: .currency),
            startingEquity: IOSDecoding.double(c, .startingEquity) ?? 0,
            equity: IOSDecoding.double(c, .equity) ?? 0,
            cash: IOSDecoding.double(c, .cash) ?? 0,
            buyingPower: IOSDecoding.double(c, .buyingPower) ?? 0,
            marginBuyingPower2x: IOSDecoding.double(c, .marginBuyingPower2x),
            dayTradeBuyingPower4x: IOSDecoding.double(c, .dayTradeBuyingPower4x),
            usedMargin: IOSDecoding.double(c, .usedMargin) ?? 0,
            frozenMargin: IOSDecoding.double(c, .frozenMargin) ?? 0,
            realizedPnl: IOSDecoding.double(c, .realizedPnl) ?? 0,
            unrealizedPnl: IOSDecoding.double(c, .unrealizedPnl) ?? 0,
            totalPnl: IOSDecoding.double(c, .totalPnl) ?? 0,
            openCount: IOSDecoding.int(c, .openCount) ?? 0,
            pendingCount: IOSDecoding.int(c, .pendingCount) ?? 0,
            closedCount: IOSDecoding.int(c, .closedCount) ?? 0,
            winRatePct: IOSDecoding.double(c, .winRatePct)
        )
    }
}

struct IOSPaperPositionItem: Codable, Identifiable, Hashable {
    let id: String
    var signalId: String? = nil
    let symbol: String
    var sourceType: String? = nil
    var side: String = "long"
    var entryPrice: Double = 0
    var currentPrice: Double = 0
    var stopLoss: Double? = nil
    var takeProfit: Double? = nil
    var sizeUsdt: Double = 0
    var status: String = "open"
    var exitPrice: Double? = nil
    var exitReason: String? = nil
    var pnlPct: Double = 0
    var pnlUsdt: Double = 0
    var openedAt: String? = nil
    var closedAt: String? = nil

    var isShort: Bool { side.lowercased() == "short" || side.lowercased() == "sell" }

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

    private enum FallbackKeys: String, CodingKey {
        case direction, signalId, symbol
    }
}

extension IOSPaperPositionItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fb = try? decoder.container(keyedBy: FallbackKeys.self)
        let symbol = IOSDecoding.string(c, .symbol) ?? "—"
        let id = IOSDecoding.string(c, .id) ?? IOSDecoding.string(c, .signalId) ?? "pos-\(symbol)"
        let signalId = IOSDecoding.string(c, .signalId) ?? fb.flatMap { try? $0.decodeIfPresent(String.self, forKey: .signalId) }
        let entry = IOSDecoding.double(c, .entryPrice) ?? 0
        self.init(
            id: id,
            signalId: signalId,
            symbol: IOSDecoding.string(c, .symbol) ?? "—",
            sourceType: try c.decodeIfPresent(String.self, forKey: .sourceType),
            side: IOSDecoding.string(c, .side) ?? (fb.flatMap { try? $0.decodeIfPresent(String.self, forKey: .direction) }) ?? "long",
            entryPrice: entry,
            currentPrice: IOSDecoding.double(c, .currentPrice) ?? entry,
            stopLoss: IOSDecoding.double(c, .stopLoss),
            takeProfit: IOSDecoding.double(c, .takeProfit),
            sizeUsdt: IOSDecoding.double(c, .sizeUsdt) ?? 0,
            status: IOSDecoding.string(c, .status) ?? "open",
            exitPrice: IOSDecoding.double(c, .exitPrice),
            exitReason: try c.decodeIfPresent(String.self, forKey: .exitReason),
            pnlPct: IOSDecoding.double(c, .pnlPct) ?? 0,
            pnlUsdt: IOSDecoding.double(c, .pnlUsdt) ?? 0,
            openedAt: try c.decodeIfPresent(String.self, forKey: .openedAt),
            closedAt: try c.decodeIfPresent(String.self, forKey: .closedAt)
        )
    }
}

struct IOSPaperPositionsEnvelope: Decodable {
    let positions: [IOSPaperPositionItem]
    let total: Int
}

extension IOSPaperPositionsEnvelope {
    init(from decoder: Decoder) throws {
        if let arr = try? [IOSPaperPositionItem](from: decoder) {
            positions = arr
            total = arr.count
            return
        }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        positions = (try? c.decodeIfPresent([IOSPaperPositionItem].self, forKey: .positions)) ?? []
        total = IOSDecoding.int(c, .total) ?? positions.count
    }

    private enum CodingKeys: String, CodingKey { case positions, total }
}

// MARK: - Signals & Evidence

struct IOSSignalEvidence: Decodable, Identifiable, Hashable {
    let id: String
    let evidenceType: String
    var evidenceRef: String? = nil
    var detail: String = ""
    var qualityScore: Double? = nil
    var sourceUri: String? = nil
    var createdAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case id
        case evidenceType = "evidence_type"
        case evidenceRef = "evidence_ref"
        case evidencePayload = "evidence_payload"
        case qualityScore = "quality_score"
        case sourceUri = "source_uri"
        case createdAt = "created_at"
        case summary, title, text
    }
}

extension IOSSignalEvidence {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let type = IOSDecoding.string(c, .evidenceType) ?? "evidence"
        var detail = ""
        if let payload = try? c.decodeIfPresent([String: AnyCodable].self, forKey: .evidencePayload) {
            detail = summarizePayload(payload)
        } else if let s = try? c.decodeIfPresent(String.self, forKey: .evidencePayload), !s.isEmpty {
            detail = IOSDecoding.shortText(for: s, maxLength: 400)
        }
        if detail.isEmpty, let raw = try? c.decodeIfPresent(AnyCodable.self, forKey: .evidencePayload) {
            detail = IOSDecoding.shortText(for: raw.value, maxLength: 400)
        }
        if detail.isEmpty {
            detail = (try? c.decodeIfPresent(String.self, forKey: .summary))
                ?? (try? c.decodeIfPresent(String.self, forKey: .text))
                ?? (try? c.decodeIfPresent(String.self, forKey: .title))
                ?? type
        }
        self.init(
            id: IOSDecoding.string(c, .id) ?? "\(type)|\(detail.prefix(40))",
            evidenceType: type,
            evidenceRef: try c.decodeIfPresent(String.self, forKey: .evidenceRef),
            detail: detail,
            qualityScore: IOSDecoding.double(c, .qualityScore),
            sourceUri: try c.decodeIfPresent(String.self, forKey: .sourceUri),
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt)
        )
    }
}

struct IOSSignalLifecycleEvent: Codable, Identifiable, Hashable {
    let id: String
    let eventType: String
    var fromStatus: String? = nil
    var toStatus: String? = nil
    var reason: String? = nil
    var actor: String? = nil
    var createdAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case id
        case eventType = "event_type"
        case fromStatus = "from_status"
        case toStatus = "to_status"
        case reason, actor
        case createdAt = "created_at"
    }
}

extension IOSSignalLifecycleEvent {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let fromStatus = try c.decodeIfPresent(String.self, forKey: .fromStatus)
        let toStatus = try c.decodeIfPresent(String.self, forKey: .toStatus)
        let type = IOSDecoding.string(c, .eventType) ?? "lifecycle"
        self.init(
            id: IOSDecoding.string(c, .id) ?? "\(type)|\(fromStatus ?? "")|\(toStatus ?? "")|\((try? c.decodeIfPresent(String.self, forKey: .createdAt)) ?? "")",
            eventType: type,
            fromStatus: fromStatus,
            toStatus: toStatus,
            reason: try c.decodeIfPresent(String.self, forKey: .reason),
            actor: try c.decodeIfPresent(String.self, forKey: .actor),
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt)
        )
    }
}

struct IOSSignalItem: Decodable, Identifiable, Hashable {
    let id: String
    var symbol: String = "—"
    var direction: String = "long"
    var status: String = "active"
    var score: Double? = nil
    var confidence: Double = 0
    var sourceType: String? = nil
    var timeframe: String? = nil
    var thesis: String? = nil
    var reasoning: String? = nil
    var riskLevel: String? = nil
    var createdAt: String? = nil
    var expiresAt: String? = nil
    var canLiveTrade: Bool = false
    var entryPrice: Double? = nil
    var stopLoss: Double? = nil
    var takeProfit: Double? = nil
    var triggerCondition: [String: AnyCodable]? = nil
    var currentState: [String: AnyCodable]? = nil
    var evidence: [IOSSignalEvidence] = []
    var lifecycleEvents: [IOSSignalLifecycleEvent] = []

    var isShort: Bool { direction.lowercased() == "short" || direction.lowercased() == "sell" }

    var confidencePct: Int {
        let pct = confidence <= 1.0 ? confidence * 100 : confidence
        return Int(min(100, max(0, pct)).rounded())
    }

    var displayThesis: String {
        if let t = thesis, !t.isEmpty { return t }
        if let r = reasoning, !r.isEmpty { return r }
        return L10n.zh("触发结构化量化条件，点击查看证据链与生命周期。", en: "Structured quant trigger; tap to inspect evidence and lifecycle.")
    }

    enum CodingKeys: String, CodingKey {
        case id, symbol, direction, status, score, confidence
        case sourceType = "source_type"
        case timeframe, thesis, reasoning
        case riskLevel = "risk_level"
        case createdAt = "created_at"
        case expiresAt = "expires_at"
        case canLiveTrade = "can_live_trade"
        case entryPrice = "entry_price"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case triggerCondition = "trigger_condition"
        case currentState = "current_state"
        case evidence
        case lifecycleEvents = "lifecycle_events"
    }

    private enum ExtraKeys: String, CodingKey {
        case structuredOutput = "structured_output"
    }
}

extension IOSSignalItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let ex = try? decoder.container(keyedBy: ExtraKeys.self)

        let trigger = try? c.decodeIfPresent([String: AnyCodable].self, forKey: .triggerCondition)
        let state = try? c.decodeIfPresent([String: AnyCodable].self, forKey: .currentState)
        let structured = try? ex?.decodeIfPresent([String: AnyCodable].self, forKey: .structuredOutput)

        let topEntry = IOSDecoding.double(c, .entryPrice)
        let topSL = IOSDecoding.double(c, .stopLoss)
        let topTP = IOSDecoding.double(c, .takeProfit)

        self.init(
            id: IOSDecoding.string(c, .id) ?? "",
            symbol: IOSDecoding.string(c, .symbol) ?? "—",
            direction: IOSDecoding.string(c, .direction) ?? "long",
            status: IOSDecoding.string(c, .status) ?? "active",
            score: IOSDecoding.double(c, .score),
            confidence: IOSDecoding.double(c, .confidence) ?? 0,
            sourceType: try c.decodeIfPresent(String.self, forKey: .sourceType),
            timeframe: try c.decodeIfPresent(String.self, forKey: .timeframe),
            thesis: try c.decodeIfPresent(String.self, forKey: .thesis),
            reasoning: IOSDecoding.string(c, .reasoning),
            riskLevel: try c.decodeIfPresent(String.self, forKey: .riskLevel),
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt),
            expiresAt: try c.decodeIfPresent(String.self, forKey: .expiresAt),
            canLiveTrade: (try? c.decodeIfPresent(Bool.self, forKey: .canLiveTrade)) ?? false,
            entryPrice: topEntry ?? Self.findLevel(["entry_price", "entryPrice", "entry", "limit_price", "reference_price", "price"], in: [trigger, state, structured]) ?? Self.findLevel(["current_price"], in: [trigger, state, structured]),
            stopLoss: topSL ?? Self.findLevel(["stop_loss", "stopLoss", "sl", "stop_price"], in: [trigger, state, structured]),
            takeProfit: topTP ?? Self.findLevel(["take_profit", "takeProfit", "tp"], in: [trigger, state, structured]),
            triggerCondition: trigger,
            currentState: state,
            evidence: (try? c.decodeIfPresent([IOSSignalEvidence].self, forKey: .evidence)) ?? [],
            lifecycleEvents: (try? c.decodeIfPresent([IOSSignalLifecycleEvent].self, forKey: .lifecycleEvents)) ?? []
        )
    }

    private static func findLevel(_ keys: [String], in dicts: [[String: AnyCodable]?]) -> Double? {
        let subDictKeys = ["levels", "order", "position", "risk"]
        for dictOpt in dicts {
            guard let dict = dictOpt else { continue }
            for key in keys {
                if let v = numericPositive(dict[key]?.value) { return v }
            }
            for subKey in subDictKeys {
                if let sub = dict[subKey]?.value as? [String: Any] {
                    for key in keys {
                        if let v = numericPositive(sub[key]) { return v }
                    }
                }
            }
        }
        return nil
    }

    private static func numericPositive(_ any: Any?) -> Double? {
        guard let v = IOSDecoding.doubleValue(from: any), v > 0 else { return nil }
        return v
    }
}

// MARK: - AI Research

struct IOSResearchRunItem: Codable, Identifiable, Hashable {
    let id: Int
    var symbol: String = "—"
    var assetType: String? = nil
    var status: String = "pending"
    var rating: String? = nil
    var confidence: Double? = nil
    var finalDecision: String? = nil
    var provider: String? = nil
    var model: String? = nil
    var createdAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, symbol, status, rating, confidence, provider, model
        case assetType = "asset_type"
        case finalDecision = "final_decision"
        case createdAt = "created_at"
    }
}

extension IOSResearchRunItem {
    private enum ExtraKeys: String, CodingKey {
        case runtimeConfig = "runtime_config"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let ex = try? decoder.container(keyedBy: ExtraKeys.self)
        let runtime = ex.flatMap { try? $0.decodeIfPresent([String: AnyCodable].self, forKey: .runtimeConfig) }
        let modelName = (try? c.decodeIfPresent(String.self, forKey: .model))
            ?? runtime.flatMap { ($0["llm_model"]?.value as? String) ?? ($0["model"]?.value as? String) }
        self.init(
            id: IOSDecoding.int(c, .id) ?? 0,
            symbol: IOSDecoding.string(c, .symbol) ?? "—",
            assetType: try c.decodeIfPresent(String.self, forKey: .assetType),
            status: IOSDecoding.string(c, .status) ?? "pending",
            rating: try c.decodeIfPresent(String.self, forKey: .rating),
            confidence: IOSDecoding.double(c, .confidence),
            finalDecision: try c.decodeIfPresent(String.self, forKey: .finalDecision),
            provider: try c.decodeIfPresent(String.self, forKey: .provider),
            model: modelName,
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt)
        )
    }
}

// MARK: - Alerts

struct IOSAlertRule: Codable, Identifiable, Hashable {
    let id: Int
    var symbol: String = ""
    var conditionType: String = "price_above"
    var threshold: Double = 0
    var enabled: Bool = true
    var triggerCount: Int = 0
    var note: String = ""
    var channels: [String] = ["inbox"]
    var cooldownMinutes: Int = 30
    var lastTriggeredAt: String? = nil
    var lastObservedValue: Double? = nil
    var market: String? = nil
    var createdAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, symbol, threshold, enabled, note, channels, market
        case conditionType = "condition_type"
        case triggerCount = "trigger_count"
        case cooldownMinutes = "cooldown_minutes"
        case lastTriggeredAt = "last_triggered_at"
        case lastObservedValue = "last_observed_value"
        case createdAt = "created_at"
    }
}

extension IOSAlertRule {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: IOSDecoding.int(c, .id) ?? 0,
            symbol: IOSDecoding.string(c, .symbol) ?? "",
            conditionType: IOSDecoding.string(c, .conditionType) ?? "price_above",
            threshold: IOSDecoding.double(c, .threshold) ?? 0,
            enabled: (try? c.decodeIfPresent(Bool.self, forKey: .enabled)) ?? true,
            triggerCount: IOSDecoding.int(c, .triggerCount) ?? 0,
            note: try c.decodeIfPresent(String.self, forKey: .note) ?? "",
            channels: IOSDecoding.strings(c, .channels) ?? ["inbox"],
            cooldownMinutes: IOSDecoding.int(c, .cooldownMinutes) ?? 30,
            lastTriggeredAt: try c.decodeIfPresent(String.self, forKey: .lastTriggeredAt),
            lastObservedValue: IOSDecoding.double(c, .lastObservedValue),
            market: try c.decodeIfPresent(String.self, forKey: .market),
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt)
        )
    }
}

struct IOSAlertsEnvelope: Decodable {
    let alerts: [IOSAlertRule]
    let total: Int

    private enum CodingKeys: String, CodingKey { case alerts, total }

    init(from decoder: Decoder) throws {
        if let arr = try? [IOSAlertRule](from: decoder) {
            alerts = arr
            total = arr.count
            return
        }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        alerts = (try? c.decodeIfPresent([IOSAlertRule].self, forKey: .alerts)) ?? []
        total = IOSDecoding.int(c, .total) ?? alerts.count
    }
}

// MARK: - Deployments & Strategy Runs

struct IOSDeploymentItem: Codable, Identifiable, Hashable {
    let id: Int
    var name: String = "策略部署"
    var symbols: [String] = []
    var timeframe: String = ""
    var brokerProvider: String = "paper"
    var executionMode: String? = nil
    var engineDriver: String? = nil
    var status: String = "unknown"
    var capitalBudget: Double? = nil
    var riskPerTradePct: Double? = nil
    var stopLossPct: Double? = nil
    var takeProfitPct: Double? = nil
    var lastEvaluatedAt: String? = nil
    var lastSignal: String? = nil
    var lastError: String? = nil
    var totalOrders: Int = 0
    var realizedPnl: Double? = nil
    var unrealizedPnl: Double? = nil

    var timeframeLabel: String { timeframe.isEmpty ? "—" : timeframe }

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
        case unrealizedPnl = "unrealized_pnl"
    }
}

extension IOSDeploymentItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: IOSDecoding.int(c, .id) ?? 0,
            name: IOSDecoding.string(c, .name) ?? L10n.zh("策略部署", en: "Strategy Bot"),
            symbols: IOSDecoding.strings(c, .symbols) ?? [],
            timeframe: IOSDecoding.string(c, .timeframe) ?? "",
            brokerProvider: IOSDecoding.string(c, .brokerProvider) ?? "paper",
            executionMode: try c.decodeIfPresent(String.self, forKey: .executionMode),
            engineDriver: try c.decodeIfPresent(String.self, forKey: .engineDriver),
            status: IOSDecoding.string(c, .status) ?? "unknown",
            capitalBudget: IOSDecoding.double(c, .capitalBudget),
            riskPerTradePct: IOSDecoding.double(c, .riskPerTradePct),
            stopLossPct: IOSDecoding.double(c, .stopLossPct),
            takeProfitPct: IOSDecoding.double(c, .takeProfitPct),
            lastEvaluatedAt: try c.decodeIfPresent(String.self, forKey: .lastEvaluatedAt),
            lastSignal: try c.decodeIfPresent(String.self, forKey: .lastSignal),
            lastError: try c.decodeIfPresent(String.self, forKey: .lastError),
            totalOrders: IOSDecoding.int(c, .totalOrders) ?? 0,
            realizedPnl: IOSDecoding.double(c, .realizedPnl),
            unrealizedPnl: IOSDecoding.double(c, .unrealizedPnl)
        )
    }
}

struct IOSDeploymentsEnvelope: Decodable {
    let deployments: [IOSDeploymentItem]

    private enum CodingKeys: String, CodingKey { case deployments }

    init(from decoder: Decoder) throws {
        if let arr = try? [IOSDeploymentItem](from: decoder) {
            deployments = arr
            return
        }
        let c = try decoder.container(keyedBy: CodingKeys.self)
        deployments = (try? c.decodeIfPresent([IOSDeploymentItem].self, forKey: .deployments)) ?? []
    }
}

struct IOSDeploymentControlResponse: Decodable {
    var deployment: IOSDeploymentItem? = nil
    var action: String? = nil
    var status: String? = nil
}

struct IOSStrategyRunItem: Codable, Identifiable, Hashable {
    let id: String
    var mode: String = ""
    var status: String = ""
    var createdAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, mode, status
        case createdAt = "created_at"
    }
}

extension IOSStrategyRunItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: IOSDecoding.string(c, .id) ?? "",
            mode: IOSDecoding.string(c, .mode) ?? "",
            status: IOSDecoding.string(c, .status) ?? "",
            createdAt: try c.decodeIfPresent(String.self, forKey: .createdAt)
        )
    }
}

struct IOSStrategyRunLedgerEvent: Decodable, Identifiable, Hashable {
    let id: String
    var eventType: String = "event"
    var sourceSystem: String? = nil
    var eventTime: String? = nil
    var detailSummary: String = ""

    enum CodingKeys: String, CodingKey {
        case id
        case eventType = "event_type"
        case sourceSystem = "source_system"
        case eventTime = "event_time"
        case normalizedPayload = "normalized_payload"
    }
}

extension IOSStrategyRunLedgerEvent {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let payload = try? c.decodeIfPresent([String: AnyCodable].self, forKey: .normalizedPayload)
        let eventType = IOSDecoding.string(c, .eventType) ?? "event"
        let eventTime = try c.decodeIfPresent(String.self, forKey: .eventTime)
        self.init(
            id: IOSDecoding.string(c, .id) ?? "\(eventType)|\(eventTime ?? "")",
            eventType: eventType,
            sourceSystem: try c.decodeIfPresent(String.self, forKey: .sourceSystem),
            eventTime: eventTime,
            detailSummary: summarizePayload(payload)
        )
    }
}

// MARK: - AI News Digest & Timeline

struct IOSHotspotsAIDigestResponse: Decodable {
    var digest: IOSNewsDigestBlock? = nil
    var timeline: [IOSNewsTimelineItem] = []
    var total: Int = 0
    var activeSources: [String]? = nil
    var state: String? = nil
    var fetchedAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case digest, timeline, total, state
        case activeSources = "active_sources"
        case fetchedAt = "fetched_at"
    }
}

extension IOSHotspotsAIDigestResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let timeline = (try? c.decodeIfPresent([IOSNewsTimelineItem].self, forKey: .timeline)) ?? []
        self.init(
            digest: try? c.decodeIfPresent(IOSNewsDigestBlock.self, forKey: .digest),
            timeline: timeline,
            total: IOSDecoding.int(c, .total) ?? timeline.count,
            activeSources: try c.decodeIfPresent([String].self, forKey: .activeSources),
            state: try c.decodeIfPresent(String.self, forKey: .state),
            fetchedAt: try c.decodeIfPresent(String.self, forKey: .fetchedAt)
        )
    }
}

struct IOSNewsDigestBlock: Decodable {
    var headline: String = ""
    var marketTone: String = "neutral"
    var bullishCount: Int = 0
    var bearishCount: Int = 0
    var totalAnalyzed: Int = 0
    var generatedBy: String? = nil
    var bullets: [IOSNewsDigestBullet] = []

    enum CodingKeys: String, CodingKey {
        case headline, bullets
        case marketTone = "market_tone"
        case bullishCount = "bullish_count"
        case bearishCount = "bearish_count"
        case totalAnalyzed = "total_analyzed"
        case generatedBy = "generated_by"
    }
}

extension IOSNewsDigestBlock {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            headline: try c.decodeIfPresent(String.self, forKey: .headline) ?? "",
            marketTone: try c.decodeIfPresent(String.self, forKey: .marketTone) ?? "neutral",
            bullishCount: IOSDecoding.int(c, .bullishCount) ?? 0,
            bearishCount: IOSDecoding.int(c, .bearishCount) ?? 0,
            totalAnalyzed: IOSDecoding.int(c, .totalAnalyzed) ?? 0,
            generatedBy: try c.decodeIfPresent(String.self, forKey: .generatedBy),
            bullets: (try? c.decodeIfPresent([IOSNewsDigestBullet].self, forKey: .bullets)) ?? []
        )
    }
}

struct IOSNewsDigestBullet: Decodable, Identifiable, Hashable {
    var id: String { "\(theme)|\(summary)" }
    let theme: String
    let summary: String
    var sentiment: String = "neutral"
    var symbols: [String] = []
}

extension IOSNewsDigestBullet {
    private enum CodingKeys: String, CodingKey { case theme, summary, sentiment, symbols }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            theme: try c.decodeIfPresent(String.self, forKey: .theme) ?? "",
            summary: try c.decodeIfPresent(String.self, forKey: .summary) ?? "",
            sentiment: try c.decodeIfPresent(String.self, forKey: .sentiment) ?? "neutral",
            symbols: IOSDecoding.strings(c, .symbols) ?? []
        )
    }
}

struct IOSNewsTimelineItem: Decodable, Identifiable, Hashable {
    let id: String
    var source: String = ""
    var author: String = ""
    var title: String = ""
    var url: String? = nil
    var publishedAt: String = ""
    var tickers: [String] = []
    var sentimentScore: Double = 0
    var sentimentLabel: String = "neutral"
    var heatScore: Double = 0
    var market: String? = nil
    var aiTakeaway: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, source, author, title, url, tickers, market
        case publishedAt = "published_at"
        case sentimentScore = "sentiment_score"
        case sentimentLabel = "sentiment_label"
        case heatScore = "heat_score"
        case aiTakeaway = "ai_takeaway"
    }
}

extension IOSNewsTimelineItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        let publishedAt = try c.decodeIfPresent(String.self, forKey: .publishedAt) ?? ""
        self.init(
            id: IOSDecoding.string(c, .id) ?? "\(title)|\(publishedAt)",
            source: try c.decodeIfPresent(String.self, forKey: .source) ?? "",
            author: try c.decodeIfPresent(String.self, forKey: .author) ?? "",
            title: title,
            url: try c.decodeIfPresent(String.self, forKey: .url),
            publishedAt: publishedAt,
            tickers: IOSDecoding.strings(c, .tickers) ?? [],
            sentimentScore: IOSDecoding.double(c, .sentimentScore) ?? 0,
            sentimentLabel: try c.decodeIfPresent(String.self, forKey: .sentimentLabel) ?? "neutral",
            heatScore: IOSDecoding.double(c, .heatScore) ?? 0,
            market: try c.decodeIfPresent(String.self, forKey: .market),
            aiTakeaway: try c.decodeIfPresent(String.self, forKey: .aiTakeaway)
        )
    }
}

// MARK: - Broker Status, Capabilities, Order Ticket, Sizer

struct IOSBrokerStatusEnvelope: Decodable {
    let marketCapabilities: [IOSMarketCapabilityItem]?

    enum CodingKeys: String, CodingKey {
        case marketCapabilities = "market_capabilities"
    }
}

struct IOSMarketCapabilityItem: Decodable, Identifiable, Hashable {
    var id: String { marketId }
    let marketId: String
    let label: String
    var autoTradeSupported: Bool = false
    var hasAutoBroker: Bool = false
    var activeMode: String = ""
    var modeLabel: String = ""
    var currencySymbol: String? = nil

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

extension IOSMarketCapabilityItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            marketId: IOSDecoding.string(c, .marketId) ?? "",
            label: try c.decodeIfPresent(String.self, forKey: .label) ?? "",
            autoTradeSupported: (try? c.decodeIfPresent(Bool.self, forKey: .autoTradeSupported)) ?? false,
            hasAutoBroker: (try? c.decodeIfPresent(Bool.self, forKey: .hasAutoBroker)) ?? false,
            activeMode: try c.decodeIfPresent(String.self, forKey: .activeMode) ?? "",
            modeLabel: try c.decodeIfPresent(String.self, forKey: .modeLabel) ?? "",
            currencySymbol: try c.decodeIfPresent(String.self, forKey: .currencySymbol)
        )
    }
}

struct IOSOrderTicketDispatchResponse: Decodable {
    var sent: Bool? = nil
    var inboxRecorded: Bool? = nil
    var ticket: IOSOrderTicketPayload? = nil

    enum CodingKeys: String, CodingKey {
        case sent, ticket
        case inboxRecorded = "inbox_recorded"
    }
}

struct IOSOrderTicketPayload: Decodable {
    var symbol: String = ""
    var marketLabel: String? = nil
    var sideLabel: String? = nil
    var limitPrice: Double? = nil
    var referencePrice: Double? = nil
    var stopLoss: Double? = nil
    var takeProfit: Double? = nil
    var qtyLabel: String? = nil
    var currencySymbol: String? = nil
    var estimatedAmount: Double? = nil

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

extension IOSOrderTicketPayload {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            symbol: IOSDecoding.string(c, .symbol) ?? "",
            marketLabel: try c.decodeIfPresent(String.self, forKey: .marketLabel),
            sideLabel: try c.decodeIfPresent(String.self, forKey: .sideLabel),
            limitPrice: IOSDecoding.double(c, .limitPrice),
            referencePrice: IOSDecoding.double(c, .referencePrice),
            stopLoss: IOSDecoding.double(c, .stopLoss),
            takeProfit: IOSDecoding.double(c, .takeProfit),
            qtyLabel: try c.decodeIfPresent(String.self, forKey: .qtyLabel),
            currencySymbol: try c.decodeIfPresent(String.self, forKey: .currencySymbol),
            estimatedAmount: IOSDecoding.double(c, .estimatedAmount)
        )
    }
}

struct IOSAutoDiscoverResponse: Decodable {
    var createdCount: Int? = nil
    var paperOpened: Int? = nil
    var signals: [IOSSignalItem]? = nil

    enum CodingKeys: String, CodingKey {
        case createdCount = "created_count"
        case paperOpened = "paper_opened"
        case signals
    }
}

extension IOSAutoDiscoverResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            createdCount: IOSDecoding.int(c, .createdCount),
            paperOpened: IOSDecoding.int(c, .paperOpened),
            signals: (try? c.decodeIfPresent([IOSSignalItem].self, forKey: .signals)) ?? []
        )
    }
}

struct IOSPositionSizeResult: Decodable {
    var symbol: String = ""
    var market: String = ""
    var side: String = "buy"
    var entryPrice: Double = 0
    var stopLoss: Double = 0
    var takeProfit: Double? = nil
    var riskBudget: Double = 0
    var stopDistancePct: Double = 0
    var recommendedQty: Double = 0
    var notionalValue: Double = 0
    var equityUtilizationPct: Double = 0
    var rewardRiskRatio: Double? = nil
    var leverage: Double = 1
    var estimatedLiquidationPrice: Double? = nil
    var lotRule: String = ""
    var warnings: [String] = []

    enum CodingKeys: String, CodingKey {
        case symbol, market, side, warnings, leverage
        case entryPrice = "entry_price"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case riskBudget = "risk_budget"
        case stopDistancePct = "stop_distance_pct"
        case recommendedQty = "recommended_qty"
        case notionalValue = "notional_value"
        case equityUtilizationPct = "equity_utilization_pct"
        case rewardRiskRatio = "reward_risk_ratio"
        case estimatedLiquidationPrice = "est_liquidation_price"
        case lotRule = "lot_rule"
    }
}

extension IOSPositionSizeResult {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            symbol: try c.decodeIfPresent(String.self, forKey: .symbol) ?? "",
            market: try c.decodeIfPresent(String.self, forKey: .market) ?? "",
            side: try c.decodeIfPresent(String.self, forKey: .side) ?? "buy",
            entryPrice: IOSDecoding.double(c, .entryPrice) ?? 0,
            stopLoss: IOSDecoding.double(c, .stopLoss) ?? 0,
            takeProfit: IOSDecoding.double(c, .takeProfit),
            riskBudget: IOSDecoding.double(c, .riskBudget) ?? 0,
            stopDistancePct: IOSDecoding.double(c, .stopDistancePct) ?? 0,
            recommendedQty: IOSDecoding.double(c, .recommendedQty) ?? 0,
            notionalValue: IOSDecoding.double(c, .notionalValue) ?? 0,
            equityUtilizationPct: IOSDecoding.double(c, .equityUtilizationPct) ?? 0,
            rewardRiskRatio: IOSDecoding.double(c, .rewardRiskRatio),
            leverage: IOSDecoding.double(c, .leverage) ?? 1,
            estimatedLiquidationPrice: IOSDecoding.double(c, .estimatedLiquidationPrice),
            lotRule: try c.decodeIfPresent(String.self, forKey: .lotRule) ?? "",
            warnings: (try? c.decodeIfPresent([String].self, forKey: .warnings)) ?? []
        )
    }
}

struct IOSBrokerOrderResult: Decodable {
    var orderId: String? = nil
    var status: String? = nil
    var provider: String? = nil

    enum CodingKeys: String, CodingKey {
        case status, provider
        case orderId = "order_id"
        case id
    }
}

extension IOSBrokerOrderResult {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            orderId: IOSDecoding.string(c, .orderId) ?? IOSDecoding.string(c, .id),
            status: try c.decodeIfPresent(String.self, forKey: .status),
            provider: try c.decodeIfPresent(String.self, forKey: .provider)
        )
    }
}

// MARK: - Broker Overview (Live / External Accounts, Positions, Orders)

struct IOSBrokerOverviewResponse: Decodable {
    var accounts: [IOSBrokerAccountItem] = []
    var positions: [IOSBrokerPositionItem] = []
    var orders: [IOSBrokerOrderItem] = []
    var errors: [String] = []

    enum CodingKeys: String, CodingKey { case accounts, positions, orders, errors }
    private struct ErrorEntry: Decodable {
        let provider: String?
        let error: String?
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        accounts = (try? c.decodeIfPresent([IOSBrokerAccountItem].self, forKey: .accounts)) ?? []
        positions = (try? c.decodeIfPresent([IOSBrokerPositionItem].self, forKey: .positions)) ?? []
        orders = (try? c.decodeIfPresent([IOSBrokerOrderItem].self, forKey: .orders)) ?? []
        if let strings = try? c.decodeIfPresent([String].self, forKey: .errors) {
            errors = strings
        } else if let entries = try? c.decodeIfPresent([ErrorEntry].self, forKey: .errors) {
            errors = entries.map { entry in
                let p = entry.provider ?? "broker"
                return "\(p): \(entry.error ?? "error")"
            }
        } else {
            errors = []
        }
    }
}

struct IOSBrokerAccountItem: Decodable, Identifiable, Hashable {
    var id: String { "\(provider)|\(accountId)" }
    var provider: String = "broker"
    var mode: String = "live"
    var accountId: String = "default"
    var currency: String = "USD"
    var equity: Double = 0
    var cash: Double = 0
    var buyingPower: Double = 0
    var status: String? = nil
}

extension IOSBrokerAccountItem {
    private enum Keys: String, CodingKey {
        case provider, mode, currency, equity, cash, status
        case accountId = "account_id"
        case buyingPower = "buying_power"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        let provider = IOSDecoding.string(c, .provider) ?? "broker"
        let accountId = IOSDecoding.string(c, .accountId) ?? "default"
        self.init(
            provider: provider,
            mode: IOSDecoding.string(c, .mode) ?? "live",
            accountId: accountId,
            currency: IOSDecoding.string(c, .currency) ?? "USD",
            equity: IOSDecoding.double(c, .equity) ?? 0,
            cash: IOSDecoding.double(c, .cash) ?? 0,
            buyingPower: IOSDecoding.double(c, .buyingPower) ?? 0,
            status: try c.decodeIfPresent(String.self, forKey: .status)
        )
    }
}

struct IOSBrokerPositionItem: Decodable, Identifiable, Hashable {
    var id: String { "\(provider)|\(symbol)|\(posSide ?? side)" }
    let provider: String
    let symbol: String
    var side: String = "long"
    var qty: Double = 0
    var avgEntryPrice: Double = 0
    var currentPrice: Double = 0
    var unrealizedPnl: Double = 0
    var marketValue: Double? = nil
    var posSide: String? = nil
    var mgnMode: String? = nil
    var lever: Double? = nil
    var liqPrice: Double? = nil
    var mode: String? = nil

    var isShort: Bool {
        (posSide ?? side).lowercased() == "short" || (posSide ?? side).lowercased() == "sell"
    }

    enum CodingKeys: String, CodingKey {
        case provider, symbol, side, qty
        case avgEntryPrice = "avg_entry_price"
        case currentPrice = "current_price"
        case unrealizedPnl = "unrealized_pnl"
        case marketValue = "market_value"
        case posSide = "pos_side"
        case mgnMode = "mgn_mode"
        case lever
        case liqPrice = "liq_price"
        case mode
    }
}

extension IOSBrokerPositionItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            provider: IOSDecoding.string(c, .provider) ?? "broker",
            symbol: IOSDecoding.string(c, .symbol) ?? "—",
            side: IOSDecoding.string(c, .side) ?? "long",
            qty: IOSDecoding.double(c, .qty) ?? 0,
            avgEntryPrice: IOSDecoding.double(c, .avgEntryPrice) ?? 0,
            currentPrice: IOSDecoding.double(c, .currentPrice) ?? 0,
            unrealizedPnl: IOSDecoding.double(c, .unrealizedPnl) ?? 0,
            marketValue: IOSDecoding.double(c, .marketValue),
            posSide: try c.decodeIfPresent(String.self, forKey: .posSide),
            mgnMode: try c.decodeIfPresent(String.self, forKey: .mgnMode),
            lever: IOSDecoding.double(c, .lever),
            liqPrice: IOSDecoding.double(c, .liqPrice),
            mode: try c.decodeIfPresent(String.self, forKey: .mode)
        )
    }
}

struct IOSBrokerOrderItem: Decodable, Identifiable, Hashable {
    var id: String { "\(provider)|\(orderId)" }
    let provider: String
    let orderId: String
    var symbol: String = ""
    var side: String = "buy"
    var orderType: String = "market"
    var qty: Double = 0
    var filledQty: Double = 0
    var limitPrice: Double? = nil
    var status: String = ""
    var submittedAt: String? = nil
    var tdMode: String? = nil
    var posSide: String? = nil

    var remainingQty: Double {
        let rem = qty - filledQty
        return rem > 0 ? rem : qty
    }

    enum CodingKeys: String, CodingKey {
        case provider, symbol, side, qty, status
        case orderId = "order_id"
        case id
        case orderType = "order_type"
        case type
        case filledQty = "filled_qty"
        case limitPrice = "limit_price"
        case submittedAt = "submitted_at"
        case tdMode = "td_mode"
        case posSide = "pos_side"
    }
}

extension IOSBrokerOrderItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            provider: IOSDecoding.string(c, .provider) ?? "broker",
            orderId: IOSDecoding.string(c, .orderId) ?? IOSDecoding.string(c, .id) ?? "",
            symbol: IOSDecoding.string(c, .symbol) ?? "",
            side: IOSDecoding.string(c, .side) ?? "buy",
            orderType: IOSDecoding.string(c, .orderType) ?? IOSDecoding.string(c, .type) ?? "market",
            qty: IOSDecoding.double(c, .qty) ?? 0,
            filledQty: IOSDecoding.double(c, .filledQty) ?? 0,
            limitPrice: IOSDecoding.double(c, .limitPrice),
            status: IOSDecoding.string(c, .status) ?? "",
            submittedAt: try c.decodeIfPresent(String.self, forKey: .submittedAt),
            tdMode: try c.decodeIfPresent(String.self, forKey: .tdMode),
            posSide: try c.decodeIfPresent(String.self, forKey: .posSide)
        )
    }
}

// MARK: - Journal & PnL Calendar

struct IOSJournalOverviewResponse: Decodable {
    var summary: IOSJournalSummary = IOSJournalSummary()
    var equityCurve: [IOSJournalEquityPoint] = []
    var calendarPnl: [IOSJournalCalendarDay] = []
    var trades: [IOSJournalTradeItem] = []

    enum CodingKeys: String, CodingKey {
        case summary, trades
        case equityCurve = "equity_curve"
        case calendarPnl = "calendar_pnl"
    }
}

extension IOSJournalOverviewResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            summary: (try? c.decodeIfPresent(IOSJournalSummary.self, forKey: .summary)) ?? IOSJournalSummary(),
            equityCurve: (try? c.decodeIfPresent([IOSJournalEquityPoint].self, forKey: .equityCurve)) ?? [],
            calendarPnl: (try? c.decodeIfPresent([IOSJournalCalendarDay].self, forKey: .calendarPnl)) ?? [],
            trades: (try? c.decodeIfPresent([IOSJournalTradeItem].self, forKey: .trades)) ?? []
        )
    }
}

struct IOSJournalSummary: Codable {
    var totalEquityUsd: Double = 0
    var brokerEquityUsd: Double = 0
    var paperEquityUsd: Double = 0
    var dailyPnlUsd: Double = 0
    var drawdownPct: Double = 0
    var closedTrades: Int = 0
    var winRatePct: Double = 0
    var totalRealizedPnlUsd: Double = 0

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

extension IOSJournalSummary {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            totalEquityUsd: IOSDecoding.double(c, .totalEquityUsd) ?? 0,
            brokerEquityUsd: IOSDecoding.double(c, .brokerEquityUsd) ?? 0,
            paperEquityUsd: IOSDecoding.double(c, .paperEquityUsd) ?? 0,
            dailyPnlUsd: IOSDecoding.double(c, .dailyPnlUsd) ?? 0,
            drawdownPct: IOSDecoding.double(c, .drawdownPct) ?? 0,
            closedTrades: IOSDecoding.int(c, .closedTrades) ?? 0,
            winRatePct: IOSDecoding.double(c, .winRatePct) ?? 0,
            totalRealizedPnlUsd: IOSDecoding.double(c, .totalRealizedPnlUsd) ?? 0
        )
    }
}

struct IOSJournalEquityPoint: Decodable, Identifiable, Hashable {
    var id: String { date }
    let date: String
    var totalEquityUsd: Double = 0
    var paperEquityUsd: Double = 0
    var brokerEquityUsd: Double = 0
    var dailyPnlUsd: Double = 0
    var drawdownPct: Double = 0

    enum CodingKeys: String, CodingKey {
        case date
        case totalEquityUsd = "total_equity_usd"
        case paperEquityUsd = "paper_equity_usd"
        case brokerEquityUsd = "broker_equity_usd"
        case dailyPnlUsd = "daily_pnl_usd"
        case drawdownPct = "drawdown_pct"
    }
}

extension IOSJournalEquityPoint {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            date: IOSDecoding.string(c, .date) ?? "",
            totalEquityUsd: IOSDecoding.double(c, .totalEquityUsd) ?? 0,
            paperEquityUsd: IOSDecoding.double(c, .paperEquityUsd) ?? 0,
            brokerEquityUsd: IOSDecoding.double(c, .brokerEquityUsd) ?? 0,
            dailyPnlUsd: IOSDecoding.double(c, .dailyPnlUsd) ?? 0,
            drawdownPct: IOSDecoding.double(c, .drawdownPct) ?? 0
        )
    }
}

struct IOSJournalCalendarDay: Decodable, Identifiable, Hashable {
    var id: String { date }
    let date: String
    var pnlUsd: Double = 0
    var trades: Int = 0
    var wins: Int = 0

    enum CodingKeys: String, CodingKey {
        case date, trades, wins
        case pnlUsd = "pnl_usd"
    }
}

extension IOSJournalCalendarDay {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            date: IOSDecoding.string(c, .date) ?? "",
            pnlUsd: IOSDecoding.double(c, .pnlUsd) ?? 0,
            trades: IOSDecoding.int(c, .trades) ?? 0,
            wins: IOSDecoding.int(c, .wins) ?? 0
        )
    }
}

struct IOSJournalTradeItem: Codable, Identifiable, Hashable {
    var id: String { tradeRef }
    let tradeRef: String
    var accountMode: String = "paper"
    var symbol: String = ""
    var side: String = "long"
    var entryPrice: Double = 0
    var exitPrice: Double? = nil
    var pnlUsd: Double = 0
    var pnlPct: Double = 0
    var rMultiple: Double? = nil
    var setupTag: String? = nil
    var mistakeTags: [String] = []
    var notes: String = ""
    var closedAt: String? = nil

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

extension IOSJournalTradeItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            tradeRef: IOSDecoding.string(c, .tradeRef) ?? "",
            accountMode: try c.decodeIfPresent(String.self, forKey: .accountMode) ?? "paper",
            symbol: IOSDecoding.string(c, .symbol) ?? "",
            side: IOSDecoding.string(c, .side) ?? "long",
            entryPrice: IOSDecoding.double(c, .entryPrice) ?? 0,
            exitPrice: IOSDecoding.double(c, .exitPrice),
            pnlUsd: IOSDecoding.double(c, .pnlUsd) ?? 0,
            pnlPct: IOSDecoding.double(c, .pnlPct) ?? 0,
            rMultiple: IOSDecoding.double(c, .rMultiple),
            setupTag: try c.decodeIfPresent(String.self, forKey: .setupTag),
            mistakeTags: (try? c.decodeIfPresent([String].self, forKey: .mistakeTags)) ?? [],
            notes: try c.decodeIfPresent(String.self, forKey: .notes) ?? "",
            closedAt: try c.decodeIfPresent(String.self, forKey: .closedAt)
        )
    }
}

struct IOSGenericStatusResponse: Decodable {
    var status: String? = nil
    var sent: Bool? = nil
    var accepted: Bool? = nil
    var message: String? = nil
}

// MARK: - Candles, Tape, Scanner, Radar

struct IOSCandlesEnvelope: Decodable {
    var symbol: String = ""
    var timeframe: String = ""
    var candles: [IOSCandleBar] = []

    private enum CodingKeys: String, CodingKey { case symbol, timeframe, candles }
}

extension IOSCandlesEnvelope {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            symbol: IOSDecoding.string(c, .symbol) ?? "",
            timeframe: IOSDecoding.string(c, .timeframe) ?? "",
            candles: (try? c.decodeIfPresent([IOSCandleBar].self, forKey: .candles)) ?? []
        )
    }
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

    enum CodingKeys: String, CodingKey { case time, open, high, low, close, volume }
}

extension IOSCandleBar {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            time: IOSDecoding.int(c, .time) ?? 0,
            open: IOSDecoding.double(c, .open) ?? 0,
            high: IOSDecoding.double(c, .high) ?? 0,
            low: IOSDecoding.double(c, .low) ?? 0,
            close: IOSDecoding.double(c, .close) ?? 0,
            volume: IOSDecoding.double(c, .volume) ?? 0
        )
    }
}

struct IOSMarketTapeEnvelope: Decodable {
    let state: String?
    var items: [IOSMarketTapeItem] = []

    enum CodingKeys: String, CodingKey { case state, items }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = try c.decodeIfPresent(String.self, forKey: .state)
        items = (try? c.decodeIfPresent([IOSMarketTapeItem].self, forKey: .items)) ?? []
    }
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
    var marketId: String? = nil
    var sourceMode: String? = nil
    var totalPairs: Int? = nil
    var l0EligiblePairs: Int? = nil
    var breadth: IOSScannerBreadth? = nil
    var items: [IOSScannerMarketItem] = []

    enum CodingKeys: String, CodingKey {
        case breadth, items
        case marketId = "market_id"
        case sourceMode = "source_mode"
        case totalPairs = "total_pairs"
        case l0EligiblePairs = "l0_eligible_pairs"
    }
}

extension IOSScannerSnapshotResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            marketId: try c.decodeIfPresent(String.self, forKey: .marketId),
            sourceMode: try c.decodeIfPresent(String.self, forKey: .sourceMode),
            totalPairs: IOSDecoding.int(c, .totalPairs),
            l0EligiblePairs: IOSDecoding.int(c, .l0EligiblePairs),
            breadth: try? c.decodeIfPresent(IOSScannerBreadth.self, forKey: .breadth),
            items: (try? c.decodeIfPresent([IOSScannerMarketItem].self, forKey: .items)) ?? []
        )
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

struct IOSScannerMarketItem: Decodable, Identifiable, Hashable {
    var id: String { symbol }
    let symbol: String
    var name: String? = nil
    var sector: String? = nil
    var sectorId: String? = nil
    var direction: String? = nil
    var score: Double? = nil
    var last: Double? = nil
    var price: Double? = nil
    var changePct24h: Double? = nil
    var changePct: Double? = nil
    var quoteVolume24h: Double? = nil

    var effectivePrice: Double { price ?? last ?? 0 }
    var effectiveChangePct: Double { changePct24h ?? changePct ?? 0 }
    var sectorDisplayName: String { sector ?? sectorId ?? "—" }

    enum CodingKeys: String, CodingKey {
        case symbol, name, sector, last, price, direction, score
        case sectorId = "sector_id"
        case sectorName = "sector_name"
        case change24h = "change_24h_pct"
        case changePct24h = "change_pct_24h"
        case changePct = "change_pct"
        case quoteVolume24h = "quote_volume_24h"
    }
}

extension IOSScannerMarketItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            symbol: IOSDecoding.string(c, .symbol) ?? "—",
            name: try c.decodeIfPresent(String.self, forKey: .name),
            sector: (try? c.decodeIfPresent(String.self, forKey: .sectorName)) ?? (try? c.decodeIfPresent(String.self, forKey: .sector)),
            sectorId: try c.decodeIfPresent(String.self, forKey: .sectorId),
            direction: try c.decodeIfPresent(String.self, forKey: .direction),
            score: IOSDecoding.double(c, .score),
            last: IOSDecoding.double(c, .last),
            price: IOSDecoding.double(c, .price),
            changePct24h: IOSDecoding.double(c, .change24h) ?? IOSDecoding.double(c, .changePct24h),
            changePct: IOSDecoding.double(c, .changePct),
            quoteVolume24h: IOSDecoding.double(c, .quoteVolume24h)
        )
    }
}

struct IOSScannerScanResponse: Decodable {
    var presetId: String? = nil
    var marketId: String? = nil
    var hits: [IOSScannerHitItem]? = nil

    enum CodingKeys: String, CodingKey {
        case hits
        case presetId = "preset_id"
        case marketId = "market_id"
    }
}

extension IOSScannerScanResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            presetId: try c.decodeIfPresent(String.self, forKey: .presetId),
            marketId: try c.decodeIfPresent(String.self, forKey: .marketId),
            hits: (try? c.decodeIfPresent([IOSScannerHitItem].self, forKey: .hits)) ?? []
        )
    }
}

struct IOSScannerHitItem: Decodable, Identifiable, Hashable {
    var id: String { hitId }
    let hitId: String
    let symbol: String
    var presetId: String? = nil
    var sectorName: String? = nil
    var direction: String? = nil
    var score: Double? = nil
    var last: Double? = nil
    var price: Double? = nil
    var changePct24h: Double? = nil
    var tags: [String] = []
    var signalId: String? = nil
    var detectedAt: String? = nil
    var reason: String? = nil
    var summary: String? = nil

    var effectivePrice: Double { price ?? last ?? 0 }

    var displaySummary: String {
        if let s = summary, !s.isEmpty { return s }
        if let r = reason, !r.isEmpty { return r }
        var parts: [String] = []
        if let d = direction, !d.isEmpty { parts.append(d.uppercased()) }
        if let sec = sectorName, !sec.isEmpty { parts.append(sec) }
        parts.append(contentsOf: tags.prefix(3))
        return parts.joined(separator: " · ")
    }

    enum CodingKeys: String, CodingKey {
        case symbol, score, last, price, reason, summary, direction, tags
        case hitId = "id"
        case presetId = "preset_id"
        case sectorName = "sector_name"
        case sector
        case change24h = "change_24h_pct"
        case changePct24h = "change_pct_24h"
        case changePct = "change_pct"
        case signalId = "signal_id"
        case detectedAt = "detected_at"
    }
}

extension IOSScannerHitItem {
    private enum ExtraKeys: String, CodingKey { case hit_id }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let symbol = IOSDecoding.string(c, .symbol) ?? "—"
        let score = IOSDecoding.double(c, .score)
        let detectedAt = try c.decodeIfPresent(String.self, forKey: .detectedAt)
        let ex = try? decoder.container(keyedBy: ExtraKeys.self)
        self.init(
            hitId: IOSDecoding.string(c, .hitId) ?? (ex.flatMap { IOSDecoding.string($0, .hit_id) }) ?? "\(symbol)|\(score ?? 0)|\(detectedAt ?? "")",
            symbol: symbol,
            presetId: try c.decodeIfPresent(String.self, forKey: .presetId),
            sectorName: (try? c.decodeIfPresent(String.self, forKey: .sectorName)) ?? (try? c.decodeIfPresent(String.self, forKey: .sector)),
            direction: try c.decodeIfPresent(String.self, forKey: .direction),
            score: score,
            last: IOSDecoding.double(c, .last),
            price: IOSDecoding.double(c, .price),
            changePct24h: IOSDecoding.double(c, .change24h) ?? IOSDecoding.double(c, .changePct24h) ?? IOSDecoding.double(c, .changePct),
            tags: IOSDecoding.strings(c, .tags) ?? [],
            signalId: try c.decodeIfPresent(String.self, forKey: .signalId),
            detectedAt: detectedAt,
            reason: try c.decodeIfPresent(String.self, forKey: .reason),
            summary: try c.decodeIfPresent(String.self, forKey: .summary)
        )
    }
}

struct IOSRadarOverviewResponse: Decodable {
    var activeCases: [IOSRadarCaseSummary] = []
    var totalActive: Int? = nil
    var highRiskSymbols: [String]? = nil

    enum CodingKeys: String, CodingKey {
        case activeCases = "active_cases"
        case totalActive = "total_active"
        case highRiskSymbols = "high_risk_symbols"
    }
}

extension IOSRadarOverviewResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            activeCases: (try? c.decodeIfPresent([IOSRadarCaseSummary].self, forKey: .activeCases)) ?? [],
            totalActive: IOSDecoding.int(c, .totalActive),
            highRiskSymbols: (try? c.decodeIfPresent([String].self, forKey: .highRiskSymbols)) ?? []
        )
    }
}

struct IOSRadarCaseSummary: Decodable, Identifiable, Hashable {
    var id: String { caseId }
    let caseId: String
    let symbol: String
    var manipulationType: String = "unknown"
    var lifecycleStage: String = "detected"
    var confidence: Double = 0
    var tradingSignalAction: String? = nil

    var normalizedConfidencePct: Double {
        confidence <= 1.0 ? confidence * 100 : confidence
    }

    enum CodingKeys: String, CodingKey {
        case symbol, confidence
        case caseId = "id"
        case manipulationType = "manipulation_type"
        case lifecycleStage = "lifecycle_stage"
        case tradingSignalAction = "trading_signal_action"
    }
}

extension IOSRadarCaseSummary {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let symbol = IOSDecoding.string(c, .symbol) ?? "—"
        let type = IOSDecoding.string(c, .manipulationType) ?? "unknown"
        self.init(
            caseId: IOSDecoding.string(c, .caseId) ?? "\(symbol)|\(type)",
            symbol: symbol,
            manipulationType: type,
            lifecycleStage: IOSDecoding.string(c, .lifecycleStage) ?? "detected",
            confidence: IOSDecoding.double(c, .confidence) ?? 0,
            tradingSignalAction: try c.decodeIfPresent(String.self, forKey: .tradingSignalAction)
        )
    }
}

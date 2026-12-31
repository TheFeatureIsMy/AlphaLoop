import Foundation

// MARK: - Strict RFC 3986 Query Encoding (single encoding: %2F, never %252F)

enum IOSAPIQuery {
    private static let strictAllowed: CharacterSet = {
        var s = CharacterSet.alphanumerics
        s.insert(charactersIn: "-._~")
        return s
    }()

    static func encode(_ value: String) -> String {
        value.addingPercentEncoding(withAllowedCharacters: strictAllowed) ?? value
    }

    static func pathSegment(_ raw: String) -> String {
        encode(raw)
    }

    /// Builds `path?name=value&...` omitting nil/empty values.
    /// `LiveNetworkClient.buildURL` assigns `percentEncodedQuery` verbatim, so encoding once here
    /// yields `symbol=BTC%2FUSDT` on the wire (never double-encoded, never raw `+` or `/`).
    static func endpoint(_ path: String, items: [URLQueryItem] = []) -> String {
        let pairs = items.compactMap { item -> String? in
            guard let value = item.value, !value.isEmpty else { return nil }
            return "\(encode(item.name))=\(encode(value))"
        }
        return pairs.isEmpty ? path : "\(path)?\(pairs.joined(separator: "&"))"
    }
}

// MARK: - Market Inference

enum IOSMarketInference {
    static func market(for symbol: String) -> String {
        let s = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        if s.hasSuffix(".SH") || s.hasSuffix(".SZ") || s.hasSuffix(".BJ") {
            return "a_share"
        }
        if s.hasSuffix(".HK") {
            return "hk_stock"
        }
        if s.count == 6, s.allSatisfy(\.isNumber) {
            return "a_share"
        }
        if s.contains("/")
            || s.contains("-USDT") || s.contains("-USDC") || s.contains("-USD-")
            || s.hasSuffix("USDT") || s.hasSuffix("USDC") || s.hasSuffix("FDUSD")
            || s.hasSuffix("-SWAP") || s.hasSuffix("-PERP") {
            return "crypto"
        }
        return "us_stock"
    }

    static func researchMarket(for symbol: String) -> String {
        switch market(for: symbol) {
        case "a_share": return "a_share"
        case "hk_stock": return "hk_stock"
        case "us_stock": return "us_stock"
        default: return "crypto"
        }
    }
}

// MARK: - Order Sizing & Close Math

struct IOSOrderSizingPlan: Equatable, Sendable {
    var riskBudget: Double
    var qty: Double
    var notional: Double
    var margin: Double
    var stopDistancePct: Double
    var rewardRiskRatio: Double?
}

enum IOSOrderSizing {
    /// Close/reduce quantity with exact 100% close and lot/precision flooring for partials.
    static func closeQuantity(positionQty: Double, fraction: Double, symbol: String, market: String? = nil) -> Double {
        guard positionQty > 0, fraction > 0, fraction.isFinite else { return 0 }
        let f = min(1.0, fraction)
        if f >= 0.999 { return positionQty }
        let mkt = market ?? IOSMarketInference.market(for: symbol)
        let raw = positionQty * f
        if mkt == "a_share" {
            return min(positionQty, floor(raw / 100.0) * 100.0)
        }
        if mkt == "crypto" {
            return floor(raw * 1e8 + 1e-6) / 1e8
        }
        return floor(raw * 1e4 + 1e-6) / 1e4
    }

    static func positionPlan(
        accountEquity: Double,
        riskPct: Double,
        entryPrice: Double,
        stopLoss: Double,
        takeProfit: Double? = nil,
        leverage: Double = 1.0,
        maxNotional: Double? = nil,
        market: String = "crypto"
    ) -> IOSOrderSizingPlan {
        let equity = max(0, accountEquity)
        let riskBudget = equity * min(max(0, riskPct), 25) / 100.0
        guard entryPrice > 0, stopLoss > 0, entryPrice != stopLoss else {
            return IOSOrderSizingPlan(riskBudget: riskBudget, qty: 0, notional: 0, margin: 0, stopDistancePct: 0, rewardRiskRatio: nil)
        }
        let lev = min(50, max(1.0, leverage))
        let distance = abs(entryPrice - stopLoss)
        var qty = floorQuantity(riskBudget / distance, market: market)

        let capNotional = min(maxNotional ?? .infinity, equity * lev)
        if qty * entryPrice > capNotional, capNotional > 0 {
            qty = floorQuantity(capNotional / entryPrice, market: market)
        }
        let notional = qty * entryPrice
        let margin = notional / lev
        let rr: Double? = takeProfit.map { abs($0 - entryPrice) / distance }
        return IOSOrderSizingPlan(
            riskBudget: riskBudget,
            qty: qty,
            notional: notional,
            margin: margin,
            stopDistancePct: distance / entryPrice * 100,
            rewardRiskRatio: rr
        )
    }

    static func floorQuantity(_ raw: Double, market: String) -> Double {
        guard raw > 0, raw.isFinite else { return 0 }
        if market == "a_share" { return floor(raw / 100.0) * 100.0 }
        if market == "crypto" { return floor(raw * 1e8 + 1e-6) / 1e8 }
        return floor(raw * 1e4 + 1e-6) / 1e4
    }
}

// MARK: - Unified Position / Open Order Action Target

struct IOSPositionTarget: Hashable, Identifiable {
    enum Kind: String, Hashable, Sendable {
        case paperOpen
        case paperPending
        case brokerPosition
        case brokerOrder
    }

    var kind: Kind
    /// Identity used by UI lists and paper pending cancel (paper position UUID).
    var id: String
    var symbol: String
    var provider: String
    var side: String
    var qty: Double
    var entryPrice: Double? = nil
    var currentPrice: Double? = nil
    var unrealizedPnl: Double? = nil
    var unrealizedPnlPct: Double? = nil
    var stopLoss: Double? = nil
    var takeProfit: Double? = nil
    var signalId: String? = nil
    var orderId: String? = nil
    var brokerMode: String? = nil
    var leverage: Double? = nil
    var liquidationPrice: Double? = nil
    var marginMode: String? = nil
    var sizeUsdt: Double? = nil

    var isShort: Bool {
        let s = side.lowercased()
        return s == "short" || s == "sell"
    }

    var isPaper: Bool { kind == .paperOpen || kind == .paperPending }
    var isOpenOrder: Bool { kind == .paperPending || kind == .brokerOrder }
    var canClosePosition: Bool { kind == .paperOpen || kind == .brokerPosition }
    var canCancelOrder: Bool { kind == .paperPending || kind == .brokerOrder }

    var sideLabel: String {
        if isOpenOrder { return side.lowercased() == "sell" ? L10n.zh("卖出", en: "Sell") : L10n.zh("买入", en: "Buy") }
        return isShort ? L10n.IOS.short : L10n.IOS.long
    }

    static let openBrokerOrderStatuses: Set<String> = [
        "open", "partially_filled", "new", "pending", "working", "accepted",
    ]

    static func isOpenBrokerOrder(_ status: String) -> Bool {
        openBrokerOrderStatuses.contains(status.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
    }

    static func from(paper pos: IOSPaperPositionItem) -> IOSPositionTarget? {
        let status = pos.status.lowercased()
        let kind: Kind
        if status == "open" {
            kind = .paperOpen
        } else if status == "pending" {
            kind = .paperPending
        } else {
            return nil
        }
        let pnlPct = pos.sizeUsdt > 0 ? (pos.pnlUsdt / pos.sizeUsdt) * 100.0 : pos.pnlPct
        return IOSPositionTarget(
            kind: kind,
            id: pos.id,
            symbol: pos.symbol,
            provider: "paper",
            side: pos.side,
            qty: pos.entryPrice > 0 ? pos.sizeUsdt / pos.entryPrice : pos.sizeUsdt,
            entryPrice: pos.entryPrice,
            currentPrice: pos.currentPrice,
            unrealizedPnl: pos.pnlUsdt,
            unrealizedPnlPct: pnlPct,
            stopLoss: pos.stopLoss,
            takeProfit: pos.takeProfit,
            signalId: pos.signalId,
            sizeUsdt: pos.sizeUsdt
        )
    }

    static func from(broker pos: IOSBrokerPositionItem) -> IOSPositionTarget {
        let pct: Double? = pos.avgEntryPrice > 0
            ? (pos.unrealizedPnl / (pos.avgEntryPrice * max(pos.qty, 1e-9))) * 100.0 * (pos.isShort ? -1 : 1)
            : nil
        return IOSPositionTarget(
            kind: .brokerPosition,
            id: pos.id,
            symbol: pos.symbol,
            provider: pos.provider,
            side: pos.posSide ?? pos.side,
            qty: abs(pos.qty),
            entryPrice: pos.avgEntryPrice,
            currentPrice: pos.currentPrice,
            unrealizedPnl: pos.unrealizedPnl,
            unrealizedPnlPct: pct,
            brokerMode: pos.mode,
            leverage: pos.lever,
            liquidationPrice: pos.liqPrice,
            marginMode: pos.mgnMode
        )
    }

    static func from(order: IOSBrokerOrderItem) -> IOSPositionTarget {
        IOSPositionTarget(
            kind: .brokerOrder,
            id: order.id,
            symbol: order.symbol,
            provider: order.provider,
            side: order.side,
            qty: order.remainingQty,
            entryPrice: order.limitPrice,
            orderId: order.orderId,
            marginMode: order.tdMode
        )
    }
}

// MARK: - Broker Order Request Body

struct IOSBrokerOrderRequestBody: Encodable {
    let symbol: String
    let side: String
    let qty: Double
    let orderType: String
    var limitPrice: Double? = nil
    var timeInForce: String = "day"
    var providerName: String? = nil
    var stopLoss: Double? = nil
    var takeProfit: Double? = nil
    var tdMode: String? = nil
    var posSide: String? = nil
    var tgtCcy: String? = nil
    var reduceOnly: Bool = false
    var leverage: Double? = nil
    var marginMode: String? = nil

    enum CodingKeys: String, CodingKey {
        case symbol, side, qty, leverage
        case orderType = "order_type"
        case limitPrice = "limit_price"
        case timeInForce = "time_in_force"
        case providerName = "provider_name"
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case tdMode = "td_mode"
        case posSide = "pos_side"
        case tgtCcy = "tgt_ccy"
        case reduceOnly = "reduce_only"
        case marginMode = "margin_mode"
    }
}

// MARK: - Position Close / Cancel Action Service

struct IOSPositionActionService {
    let client: any NetworkClientProtocol

    private struct ClosePaperBody: Encodable {
        let reason: String
    }

    /// Paper open position close → POST /api/v2/signals/{signalId}/close-paper (signalId, NOT position id).
    func closePaperPosition(target: IOSPositionTarget, reason: String = "manual_close") async throws -> IOSPaperPositionItem {
        guard target.kind == .paperOpen else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("仅已开仓的模拟持仓可执行平仓", en: "Only open paper positions can be closed"))
        }
        let trimmedSignalId = target.signalId?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let signalId = trimmedSignalId.isEmpty ? target.id : trimmedSignalId
        guard !signalId.isEmpty else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("该持仓缺少标识，无法平仓", en: "Position is missing an identifier and cannot be closed"))
        }
        let path = "/api/v2/signals/\(IOSAPIQuery.pathSegment(signalId))/close-paper"
        return try await client.post(path, body: ClosePaperBody(reason: reason))
    }

    /// Paper pending order cancel → DELETE /api/v2/brokers/orders/paper/{positionId} (position id).
    func cancelPaperPending(target: IOSPositionTarget) async throws {
        guard target.kind == .paperPending else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("仅待成交模拟挂单可撤销", en: "Only pending paper orders can be cancelled"))
        }
        let path = "/api/v2/brokers/orders/paper/\(IOSAPIQuery.pathSegment(target.id))"
        try await client.delete(path)
    }

    /// Broker reduce/close → POST /api/v2/brokers/orders with inverted side and reduce_only=true.
    /// Surfaces HTTP 423 / 403 FastAPI `detail` verbatim via thrown APIError.
    func closeOrReduceBrokerPosition(target: IOSPositionTarget, fraction: Double) async throws -> IOSBrokerOrderResult {
        guard target.kind == .brokerPosition else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("仅券商持仓支持减仓/平仓", en: "Only broker positions can be reduced or closed"))
        }
        return try await submitBrokerClose(
            provider: target.provider,
            symbol: target.symbol,
            isShort: target.isShort,
            positionQty: target.qty,
            posSide: normalizedPosSide(target.side),
            marginMode: target.marginMode,
            fraction: fraction
        )
    }

    func closeOrReduceBrokerPosition(_ pos: IOSBrokerPositionItem, fraction: Double) async throws -> IOSBrokerOrderResult {
        try await closeOrReduceBrokerPosition(target: IOSPositionTarget.from(broker: pos), fraction: fraction)
    }

    private func submitBrokerClose(
        provider: String,
        symbol: String,
        isShort: Bool,
        positionQty: Double,
        posSide: String?,
        marginMode: String?,
        fraction: Double
    ) async throws -> IOSBrokerOrderResult {
        let closeQty = IOSOrderSizing.closeQuantity(positionQty: positionQty, fraction: fraction, symbol: symbol)
        guard closeQty > 0 else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("计算出的平仓数量为 0，请改用全平或更大比例", en: "Computed close quantity is 0; use full close or a larger fraction"))
        }
        let mkt = IOSMarketInference.market(for: symbol)
        let rawMargin = marginMode?.lowercased()
        let usMargin: String? = rawMargin.flatMap {
            ["cash", "cross", "isolated", "reg_t_2x", "day_trade_4x"].contains($0) ? $0 : nil
        }
        let marginMode: String? = mkt == "crypto" ? normalizeCryptoMargin(marginMode) : (mkt == "us_stock" ? usMargin : nil)
        let tdMode: String? = ["cash", "cross", "isolated"].contains(marginMode ?? "") ? marginMode : (mkt == "crypto" ? "cross" : nil)
        let body = IOSBrokerOrderRequestBody(
            symbol: symbol,
            side: isShort ? "buy" : "sell",
            qty: closeQty,
            orderType: "market",
            providerName: provider,
            tdMode: tdMode,
            posSide: mkt == "crypto" ? posSide : nil,
            reduceOnly: true,
            marginMode: marginMode
        )
        return try await client.post("/api/v2/brokers/orders", body: body)
    }

    /// Broker cancel → DELETE /api/v2/brokers/orders/{provider}/{orderId}?symbol={strictEncodedSymbol}
    func cancelBrokerOrder(target: IOSPositionTarget) async throws {
        guard target.kind == .brokerOrder else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("该目标不是可撤销的券商订单", en: "Target is not a cancellable broker order"))
        }
        guard let orderId = target.orderId, !orderId.isEmpty else {
            throw APIError.httpError(statusCode: 422, message: L10n.zh("缺少订单号 order_id，无法撤单", en: "Missing order_id, cannot cancel"))
        }
        try await cancelBrokerOrder(provider: target.provider, orderId: orderId, symbol: target.symbol)
    }

    func cancelBrokerOrder(_ order: IOSBrokerOrderItem) async throws {
        try await cancelBrokerOrder(provider: order.provider, orderId: order.orderId, symbol: order.symbol)
    }

    func cancelBrokerOrder(provider: String, orderId: String, symbol: String) async throws {
        let base = "/api/v2/brokers/orders/\(IOSAPIQuery.pathSegment(provider))/\(IOSAPIQuery.pathSegment(orderId))"
        let endpoint = IOSAPIQuery.endpoint(base, items: [URLQueryItem(name: "symbol", value: symbol)])
        try await client.delete(endpoint)
    }

    private func normalizedPosSide(_ raw: String) -> String? {
        let s = raw.lowercased()
        return (s == "long" || s == "short") ? s : nil
    }

    private func normalizeCryptoMargin(_ raw: String?) -> String? {
        guard let m = raw?.lowercased() else { return nil }
        if m == "isolated" || m == "cross" { return m }
        return nil
    }
}

// MARK: - Alert Condition Metadata (7 backend types)

enum IOSAlertCondition: String, CaseIterable, Identifiable, Hashable, Sendable {
    case priceAbove = "price_above"
    case priceBelow = "price_below"
    case changePctAbove = "change_pct_above"
    case changePctBelow = "change_pct_below"
    case rsiBelow = "rsi_below"
    case rsiAbove = "rsi_above"
    case drawdownAbove = "drawdown_above"

    var id: String { rawValue }

    static func from(_ raw: String) -> IOSAlertCondition {
        IOSAlertCondition(rawValue: raw.lowercased()) ?? .priceAbove
    }

    var label: String {
        switch self {
        case .priceAbove: return L10n.zh("价格上破", en: "Price Above")
        case .priceBelow: return L10n.zh("价格下破", en: "Price Below")
        case .changePctAbove: return L10n.zh("24h 涨幅 ≥", en: "24h Gain ≥")
        case .changePctBelow: return L10n.zh("24h 跌幅 ≤", en: "24h Drop ≤")
        case .rsiBelow: return L10n.zh("RSI 低于", en: "RSI Below")
        case .rsiAbove: return L10n.zh("RSI 高于", en: "RSI Above")
        case .drawdownAbove: return L10n.zh("组合回撤 ≥", en: "Drawdown ≥")
        }
    }

    var unit: String {
        switch self {
        case .changePctAbove, .changePctBelow, .drawdownAbove: return "%"
        case .priceAbove, .priceBelow, .rsiBelow, .rsiAbove: return ""
        }
    }

    func defaultThreshold(referencePrice: Double?) -> Double {
        let ref = (referencePrice ?? 0) > 0 ? (referencePrice ?? 100) : 100
        switch self {
        case .priceAbove: return Self.roundPrice(ref * 1.02)
        case .priceBelow: return Self.roundPrice(ref * 0.98)
        case .changePctAbove: return 5.0
        case .changePctBelow: return -5.0
        case .rsiBelow: return 30.0
        case .rsiAbove: return 70.0
        case .drawdownAbove: return 5.0
        }
    }

    var hint: String? {
        switch self {
        case .drawdownAbove:
            return L10n.zh("按账户组合回撤快照判定（非单币种价格跌幅）", en: "Evaluated against portfolio drawdown snapshot, not symbol price")
        case .rsiBelow, .rsiAbove:
            return L10n.zh("RSI 阈值范围建议 0–100", en: "RSI threshold typically between 0 and 100")
        default:
            return nil
        }
    }

    func formattedThreshold(_ value: Double) -> String {
        let num: String
        switch self {
        case .priceAbove, .priceBelow:
            num = IOSThemeFreeFormat.price(value)
        default:
            num = value.truncatingRemainder(dividingBy: 1) == 0 ? String(Int(value)) : String(format: "%.2f", value)
        }
        return unit.isEmpty ? num : "\(num)\(unit)"
    }

    private static func roundPrice(_ v: Double) -> Double {
        if v >= 1000 { return (v * 100).rounded() / 100 }
        if v >= 1 { return (v * 10_000).rounded() / 10_000 }
        return (v * 1_000_000).rounded() / 1_000_000
    }
}

enum IOSThemeFreeFormat {
    static func price(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.2f", value) }
        if value >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }
}

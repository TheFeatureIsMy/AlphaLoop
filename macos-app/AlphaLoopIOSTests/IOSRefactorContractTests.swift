import Foundation
import XCTest
@testable import AlphaLoopIOS

// MARK: - Stub Helpers (thread-safe, Foundation-only, NSLock confined to sync methods)

private struct StubAnyEncodableBox: Encodable {
    let wrapped: any Encodable
    init(_ wrapped: any Encodable) { self.wrapped = wrapped }
    func encode(to encoder: Encoder) throws { try wrapped.encode(to: encoder) }
}

struct StubRecordedRequest: Sendable {
    let method: String
    let endpoint: String
    let bodyData: Data?

    var pathOnly: String {
        endpoint.split(separator: "?", maxSplits: 1).first.map(String.init) ?? endpoint
    }

    var jsonBody: [String: Any]? {
        guard let bodyData else { return nil }
        return (try? JSONSerialization.jsonObject(with: bodyData)) as? [String: Any]
    }
}

private enum StubReply {
    case data(Data)
    case failure(APIError)
}

final class StubNetworkClient: NetworkClientProtocol, @unchecked Sendable {
    let baseURL = URL(string: "http://127.0.0.1:8000")!
    private let lock = NSLock()
    private var recorded: [StubRecordedRequest] = []
    private var queued: [String: [StubReply]] = [:]
    private var canned: [String: StubReply] = [:]

    private static func key(_ method: String, _ endpoint: String) -> String {
        let path = endpoint.split(separator: "?", maxSplits: 1).first.map(String.init) ?? endpoint
        return "\(method.uppercased()) \(path)"
    }

    func enqueue(method: String, path: String, json: String) {
        lock.lock()
        defer { lock.unlock() }
        queued[Self.key(method, path), default: []].append(.data(Data(json.utf8)))
    }

    func enqueue(method: String, path: String, error: APIError) {
        lock.lock()
        defer { lock.unlock() }
        queued[Self.key(method, path), default: []].append(.failure(error))
    }

    func setCanned(method: String, path: String, json: String) {
        lock.lock()
        defer { lock.unlock() }
        canned[Self.key(method, path)] = .data(Data(json.utf8))
    }

    func setCannedError(method: String, path: String, error: APIError) {
        lock.lock()
        defer { lock.unlock() }
        canned[Self.key(method, path)] = .failure(error)
    }

    func allRequests() -> [StubRecordedRequest] {
        lock.lock()
        defer { lock.unlock() }
        return recorded
    }

    func requests(method: String, path: String) -> [StubRecordedRequest] {
        lock.lock()
        defer { lock.unlock() }
        return recorded.filter { $0.method == method && $0.pathOnly == path }
    }

    func resetRequests() {
        lock.lock()
        defer { lock.unlock() }
        recorded.removeAll()
    }

    private func nextReply(method: String, endpoint: String, body: (any Encodable)?) -> StubReply {
        lock.lock()
        defer { lock.unlock() }
        let bodyData: Data? = body.flatMap { try? JSONEncoder().encode(StubAnyEncodableBox($0)) }
        recorded.append(StubRecordedRequest(method: method, endpoint: endpoint, bodyData: bodyData))
        let k = Self.key(method, endpoint)
        if var list = queued[k], !list.isEmpty {
            let first = list.removeFirst()
            queued[k] = list
            return first
        }
        if let fallback = canned[k] {
            return fallback
        }
        return .failure(.httpError(statusCode: 404, message: "Unhandled stub route: \(method) \(endpoint)"))
    }

    private func perform<T: Decodable>(_ method: String, _ endpoint: String, body: (any Encodable)?) async throws -> T {
        switch nextReply(method: method, endpoint: endpoint, body: body) {
        case .data(let data):
            do {
                return try JSONDecoder().decode(T.self, from: data)
            } catch {
                throw APIError.decodingError(error)
            }
        case .failure(let error):
            throw error
        }
    }

    func get<T: Decodable>(_ endpoint: String, mock: @escaping @Sendable () -> T) async throws -> T {
        try await perform("GET", endpoint, body: nil)
    }

    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await perform("POST", endpoint, body: body)
    }

    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String], mock: @escaping @Sendable () -> T) async throws -> T {
        try await perform("POST", endpoint, body: formFields)
    }

    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await perform("PUT", endpoint, body: body)
    }

    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await perform("PATCH", endpoint, body: body)
    }

    func delete(_ endpoint: String, mock: @escaping @Sendable () -> Void) async throws {
        switch nextReply(method: "DELETE", endpoint: endpoint, body: nil) {
        case .data:
            return
        case .failure(let error):
            throw error
        }
    }
}

private final class StubSuccessBox: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0
    func increment() {
        lock.lock()
        defer { lock.unlock() }
        value += 1
    }
    func count() -> Int {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

private actor StubRefreshCallCounter {
    private(set) var calls = 0
    func increment() { calls += 1 }
}

// MARK: - Spec §11.1 Unit Tests

final class IOSRefactorContractTests: XCTestCase {
    private var previousLanguage: String?

    override func setUp() {
        super.setUp()
        previousLanguage = UserDefaults.standard.string(forKey: "app.language")
        UserDefaults.standard.set("zh-CN", forKey: "app.language")
    }

    override func tearDown() {
        if let previousLanguage {
            UserDefaults.standard.set(previousLanguage, forKey: "app.language")
        } else {
            UserDefaults.standard.removeObject(forKey: "app.language")
        }
        super.tearDown()
    }

    private func decode<T: Decodable>(_ type: T.Type, from json: String) throws -> T {
        try JSONDecoder().decode(T.self, from: Data(json.utf8))
    }

    private func alertRuleJSON(id: Int, enabled: Bool, condition: String = "price_above", symbol: String = "BTC/USDT") -> String {
        """
        {"id":\(id),"symbol":"\(symbol)","condition_type":"\(condition)","threshold":105000,"enabled":\(enabled),"trigger_count":0,"note":"","channels":["inbox"],"cooldown_minutes":30}
        """
    }

    private func paperPositionJSON(id: String, signalId: String, status: String = "open") -> String {
        """
        {"id":"\(id)","signal_id":"\(signalId)","symbol":"BTC/USDT","side":"long","entry_price":94000,"current_price":95000,"size_usdt":1000,"status":"\(status)"}
        """
    }

    // 1. Market inference
    func testMarketInferenceClassification() {
        XCTAssertEqual(IOSMarketInference.market(for: "BTC/USDT"), "crypto")
        XCTAssertEqual(IOSMarketInference.market(for: "ethusdt"), "crypto")
        XCTAssertEqual(IOSMarketInference.market(for: "SOL-USDT-SWAP"), "crypto")
        XCTAssertEqual(IOSMarketInference.market(for: "300750.SZ"), "a_share")
        XCTAssertEqual(IOSMarketInference.market(for: "688981.SH"), "a_share")
        XCTAssertEqual(IOSMarketInference.market(for: "430047.BJ"), "a_share")
        XCTAssertEqual(IOSMarketInference.market(for: "600519"), "a_share")
        XCTAssertEqual(IOSMarketInference.market(for: "00700.HK"), "hk_stock")
        XCTAssertEqual(IOSMarketInference.market(for: "NVDA"), "us_stock")
    }

    // 2. Scanner decoding aliases
    func testScannerDecodingAliases() throws {
        let item: IOSScannerMarketItem = try decode(
            IOSScannerMarketItem.self,
            from: """
            {"symbol":"BTC/USDT","sector_name":"Layer1","sector_id":"l1","price":96500.5,"change_24h_pct":4.25}
            """
        )
        XCTAssertEqual(item.price, 96500.5)
        XCTAssertEqual(item.effectivePrice, 96500.5, accuracy: 1e-9)
        XCTAssertEqual(item.changePct24h, 4.25)
        XCTAssertEqual(item.effectiveChangePct, 4.25, accuracy: 1e-9)
        XCTAssertEqual(item.sector, "Layer1")
        XCTAssertEqual(item.sectorDisplayName, "Layer1")

        let fallbackItem: IOSScannerMarketItem = try decode(
            IOSScannerMarketItem.self,
            from: #"{"symbol":"ETH/USDT","sector":"L2","last":3300,"change_pct":-1.5}"#
        )
        XCTAssertEqual(fallbackItem.effectivePrice, 3300)
        XCTAssertEqual(fallbackItem.effectiveChangePct, -1.5)
        XCTAssertEqual(fallbackItem.sectorDisplayName, "L2")

        let hit: IOSScannerHitItem = try decode(
            IOSScannerHitItem.self,
            from: """
            {"id":"hit-9","symbol":"SOL/USDT","sector_name":"DeFi","price":210.5,"change_24h_pct":6.2,"tags":["volume_surge","breakout"]}
            """
        )
        XCTAssertEqual(hit.hitId, "hit-9")
        XCTAssertEqual(hit.id, "hit-9")
        XCTAssertEqual(hit.sectorName, "DeFi")
        XCTAssertEqual(hit.tags, ["volume_surge", "breakout"])
        XCTAssertEqual(hit.effectivePrice, 210.5)
        XCTAssertEqual(hit.changePct24h ?? 0, 6.2, accuracy: 1e-9)
    }

    // 3. Risk locks (integer tenant_id) & guard key fallback
    func testRiskLocksAndGuardDecoding() async throws {
        let json = """
        {
          "state": "restricted",
          "emergency_locked": false,
          "active_locks": [
            {"lock": "manual_block", "reason": "manual test", "tenant_id": 42}
          ],
          "guards": [
            {"id": "daily_loss", "label": "日亏损", "current_value": 1.2, "limit_value": 3.0, "remaining_pct": 0.6, "status": "healthy"},
            {"key": "max_drawdown", "label": "最大回撤", "current_value": 2.0, "limit_value": 12.0, "status": "warning"}
          ]
        }
        """
        let overview: RiskOverviewBFFResponse = try decode(RiskOverviewBFFResponse.self, from: json)
        XCTAssertTrue(overview.activeLocks.contains { $0.lock == "manual_block" })
        XCTAssertEqual(overview.activeLocks.first?.tenantId, 42)
        XCTAssertEqual(overview.guards.count, 2)
        XCTAssertEqual(overview.guards[0].key, "daily_loss")
        XCTAssertEqual(overview.guards[0].id, "daily_loss")
        XCTAssertEqual(overview.guards[1].key, "max_drawdown")
        XCTAssertEqual(overview.guards[1].remainingPct, 1.0)

        // Through API client as well (no typeMismatch)
        let stub = StubNetworkClient()
        stub.setCanned(method: "GET", path: "/api/risk/overview", json: json)
        let overview2 = try await APIRiskBFF(client: stub).getOverview()
        XCTAssertEqual(overview2.activeLocks.first?.tenantId, 42)
        XCTAssertEqual(overview2.guards.first?.key, "daily_loss")
    }

    // 4. APIError detail parser & truncation
    func testAPIErrorDetailParsingAndTruncation() {
        let stringBody = Data(#"{"detail":"Manual block active"}"#.utf8)
        XCTAssertEqual(APIError.extractErrorMessage(from: stringBody, statusCode: 423), "Manual block active")

        let validationBody = Data(
            #"{"detail":[{"loc":["body","threshold"],"msg":"Input should be a valid number"},{"loc":["query","symbol"],"msg":"Field required"}]}"#.utf8
        )
        XCTAssertEqual(
            APIError.extractErrorMessage(from: validationBody, statusCode: 422),
            "threshold: Input should be a valid number; symbol: Field required"
        )

        let longRaw = String(repeating: "x", count: 250)
        let truncated = APIError.extractErrorMessage(from: Data(longRaw.utf8), statusCode: 502)
        XCTAssertEqual(truncated.count, 201)
        XCTAssertTrue(truncated.hasSuffix("…"))
        XCTAssertEqual(APIError.httpStatusCode(for: APIError.httpError(statusCode: 423, message: "x")), 423)
    }

    // 5. Deep links + navigation snapshot reducer
    func testDeepLinkParserAndNavigationReducer() throws {
        let signalUUID = "8d9b6c3a-1234-4abc-8def-0123456789ab"
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://signal/\(signalUUID)"))),
            .signal(signalUUID)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://signal?id=\(signalUUID)"))),
            .signal(signalUUID)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://alerts"))),
            .opportunities(.alerts)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://news"))),
            .opportunities(.news)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://radar"))),
            .opportunities(.radar)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://follow?symbol=ETH/USDT&side=sell"))),
            .follow(symbol: "ETH/USDT", side: "sell")
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://symbol/BTC-USDT"))),
            .symbol("BTC/USDT")
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://alerts/new?symbol=BTC/USDT&ref=60000"))),
            .alertEditor(symbol: "BTC/USDT", referencePrice: 60000)
        )
        XCTAssertEqual(
            IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://risk"))),
            .tab(.shield)
        )
        XCTAssertNil(IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "https://alphaloop://signal/abc"))))
        XCTAssertNil(IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://unknown-host"))))
        XCTAssertNil(IOSDeepLinkParser.parse(try XCTUnwrap(URL(string: "alphaloop://signal"))))

        var snap = IOSNavigationSnapshot.initial
        XCTAssertEqual(snap.selectedTab, .pulse)
        snap.activeSheet = .profile
        snap.apply(.signal(signalUUID))
        XCTAssertEqual(snap.selectedTab, .pulse)
        XCTAssertEqual(snap.opportunitySegment, .signals)
        XCTAssertEqual(snap.navigationPaths[.pulse], [.signalDetail(signalUUID)])
        XCTAssertNil(snap.activeSheet)

        snap.apply(.alertEditor(symbol: "BTC/USDT", referencePrice: 60000))
        XCTAssertEqual(snap.opportunitySegment, .alerts)
        XCTAssertEqual(snap.navigationPaths[.pulse], [.opportunities(.alerts)])
        XCTAssertEqual(snap.activeSheet, .alertEditor(symbol: "BTC/USDT", referencePrice: 60000))

        snap.apply(.follow(symbol: "ETH/USDT", side: "sell"))
        XCTAssertEqual(snap.selectedTab, .pulse)
        guard case .follow(let draft) = snap.activeSheet else {
            return XCTFail("Expected follow sheet")
        }
        XCTAssertEqual(draft.symbol, "ETH/USDT")
        XCTAssertEqual(draft.side, "sell")

        var stackSnap = IOSNavigationSnapshot.initial
        stackSnap.apply(.symbol("SOL/USDT"))
        stackSnap.apply(.symbol("SOL/USDT"))
        XCTAssertEqual(stackSnap.navigationPaths[.pulse]?.count, 1, "Duplicate symbol route on top should dedup")
        stackSnap.apply(.symbol("BTC/USDT"))
        XCTAssertEqual(stackSnap.navigationPaths[.pulse]?.count, 2)
        stackSnap.apply(.opportunities(.radar))
        XCTAssertEqual(stackSnap.navigationPaths[.pulse], [.opportunities(.radar)])
        XCTAssertEqual(stackSnap.opportunitySegment, .radar)
        stackSnap.resetAllStacksToRoot()
        XCTAssertEqual(stackSnap.navigationPaths[.pulse], [])
    }

    // 6. Strict two-channel bot filtering — never cross-fallback
    @MainActor
    func testStrictBotChannelFiltering() throws {
        let json = """
        [
          {"id":11,"name":"paper-a","broker_provider":"paper","execution_mode":"paper","status":"running"},
          {"id":12,"name":"paper-b","broker_provider":"binance","execution_mode":"paper","status":"paused"},
          {"id":13,"name":"paper-default","broker_provider":"paper","status":"running"},
          {"id":21,"name":"live-a","broker_provider":"okx","execution_mode":"live","status":"running"},
          {"id":22,"name":"broker-demo","broker_provider":"okx","execution_mode":"broker_demo","status":"running"},
          {"id":23,"name":"mislabelled-live","broker_provider":"live","execution_mode":"paper","status":"running"}
        ]
        """
        let all: [IOSDeploymentItem] = try decode([IOSDeploymentItem].self, from: json)
        let paper = StrategyBotsViewModel.filterDeployments(all, mode: .paper).map(\.id)
        let live = StrategyBotsViewModel.filterDeployments(all, mode: .live).map(\.id)

        XCTAssertTrue(paper.contains(11))
        XCTAssertTrue(paper.contains(12))
        XCTAssertTrue(paper.contains(13))
        XCTAssertFalse(paper.contains(21))
        XCTAssertFalse(paper.contains(22), "broker_demo on external broker must NOT leak into internal paper channel")
        XCTAssertFalse(paper.contains(23))

        XCTAssertFalse(live.contains(11))
        XCTAssertFalse(live.contains(12))
        XCTAssertFalse(live.contains(13))
        XCTAssertTrue(live.contains(21))
        XCTAssertFalse(live.contains(23))
        XCTAssertFalse(live.contains(22) == false, "broker_demo is an external broker channel mode")

        // Never fall back across channels when channel list is empty
        XCTAssertEqual(StrategyBotsViewModel.filterDeployments(Array(all.filter { $0.id == 21 || $0.id == 22 }), mode: .paper), [])

        let stub = StubNetworkClient()
        let vm = StrategyBotsViewModel(client: stub, accountMode: .paper)
        vm.deployments = all.filter { $0.id == 11 }
        vm.hasLoadedOnce = true
        XCTAssertFalse(vm.shouldShowEmptyState)
        vm.deployments = []
        XCTAssertTrue(vm.shouldShowEmptyState)
        vm.sectionErrors["deployments"] = "HTTP 500"
        XCTAssertFalse(vm.shouldShowEmptyState, "Fetch failure must NOT show empty state")
    }

    // 7. Close / cancel request correctness
    func testPositionCloseAndCancelEndpoints() async throws {
        let stub = StubNetworkClient()
        stub.setCanned(method: "POST", path: "/api/v2/signals/sig-uuid-1/close-paper", json: paperPositionJSON(id: "paper-uuid-1", signalId: "sig-uuid-1", status: "closed"))
        stub.setCanned(method: "POST", path: "/api/v2/signals/paper-fallback-1/close-paper", json: paperPositionJSON(id: "paper-fallback-1", signalId: "paper-fallback-1", status: "closed"))
        stub.setCanned(method: "DELETE", path: "/api/v2/brokers/orders/paper/paper-pending-1", json: #"{"status":"cancelled"}"#)
        stub.setCanned(method: "POST", path: "/api/v2/brokers/orders", json: #"{"order_id":"ord-close-1","status":"filled","provider":"okx"}"#)
        stub.setCanned(method: "DELETE", path: "/api/v2/brokers/orders/okx/ord-1", json: #"{"status":"cancelled"}"#)

        let service = IOSPositionActionService(client: stub)

        let paperTarget = IOSPositionTarget(
            kind: .paperOpen, id: "paper-uuid-1", symbol: "BTC/USDT", provider: "paper",
            side: "long", qty: 0.1, signalId: "sig-uuid-1"
        )
        let closed = try await service.closePaperPosition(target: paperTarget)
        XCTAssertEqual(closed.status, "closed")
        let paperCloseCalls = stub.requests(method: "POST", path: "/api/v2/signals/sig-uuid-1/close-paper")
        XCTAssertEqual(paperCloseCalls.count, 1, "Must close via signalId, not position UUID")
        XCTAssertEqual(paperCloseCalls.first?.jsonBody?["reason"] as? String, "manual_close")

        let fallbackTarget = IOSPositionTarget(
            kind: .paperOpen, id: "paper-fallback-1", symbol: "BTC/USDT", provider: "paper",
            side: "long", qty: 0.1, signalId: nil
        )
        _ = try await service.closePaperPosition(target: fallbackTarget, reason: "risk_exit")
        let fallbackCalls = stub.requests(method: "POST", path: "/api/v2/signals/paper-fallback-1/close-paper")
        XCTAssertEqual(fallbackCalls.count, 1)
        XCTAssertEqual(fallbackCalls.first?.jsonBody?["reason"] as? String, "risk_exit")

        let pendingTarget = IOSPositionTarget(
            kind: .paperPending, id: "paper-pending-1", symbol: "BTC/USDT", provider: "paper",
            side: "buy", qty: 0.05
        )
        try await service.cancelPaperPending(target: pendingTarget)
        XCTAssertEqual(stub.requests(method: "DELETE", path: "/api/v2/brokers/orders/paper/paper-pending-1").count, 1)

        // Pending target must never close via close-paper
        await XCTAssertThrowsErrorAsync {
            _ = try await service.closePaperPosition(target: pendingTarget)
        }

        // Short broker position closes with buy reduce_only
        let shortBroker = IOSPositionTarget(
            kind: .brokerPosition, id: "bp-1", symbol: "BTC/USDT", provider: "okx",
            side: "short", qty: 2.0, marginMode: "cross"
        )
        _ = try await service.closeOrReduceBrokerPosition(target: shortBroker, fraction: 0.5)
        let shortBody = stub.requests(method: "POST", path: "/api/v2/brokers/orders").last?.jsonBody
        XCTAssertEqual(shortBody?["side"] as? String, "buy")
        XCTAssertEqual(shortBody?["reduce_only"] as? Bool, true)
        XCTAssertEqual(shortBody?["provider_name"] as? String, "okx")
        XCTAssertEqual(shortBody?["qty"] as? Double ?? 0, 1.0, accuracy: 1e-9)

        // Long broker position closes with sell
        let longBroker = IOSPositionTarget(
            kind: .brokerPosition, id: "bp-2", symbol: "ETH/USDT", provider: "binance",
            side: "long", qty: 3.0
        )
        _ = try await service.closeOrReduceBrokerPosition(target: longBroker, fraction: 1.0)
        let longBody = stub.requests(method: "POST", path: "/api/v2/brokers/orders").last?.jsonBody
        XCTAssertEqual(longBody?["side"] as? String, "sell")
        XCTAssertEqual(longBody?["qty"] as? Double ?? 0, 3.0, accuracy: 1e-9)

        // Broker order cancel uses provider/orderId + strict symbol encoding
        let brokerOrder = IOSPositionTarget(
            kind: .brokerOrder, id: "row-ord-1", symbol: "BTC/USDT", provider: "okx",
            side: "buy", qty: 0.01, orderId: "ord-1"
        )
        try await service.cancelBrokerOrder(target: brokerOrder)
        let cancelCalls = stub.requests(method: "DELETE", path: "/api/v2/brokers/orders/okx/ord-1")
        XCTAssertEqual(cancelCalls.count, 1)
        XCTAssertTrue(cancelCalls.first?.endpoint.contains("symbol=BTC%2FUSDT") == true, "Expected %2F encoding, got \(cancelCalls.first?.endpoint ?? "")")
        XCTAssertFalse(cancelCalls.first?.endpoint.contains("%252F") == true)

        XCTAssertTrue(IOSPositionTarget.isOpenBrokerOrder("open"))
        XCTAssertTrue(IOSPositionTarget.isOpenBrokerOrder("partially_filled"))
        XCTAssertFalse(IOSPositionTarget.isOpenBrokerOrder("filled"))
        XCTAssertFalse(IOSPositionTarget.isOpenBrokerOrder("canceled"))

        // HTTP 423 surfaces full backend detail verbatim
        let detail = "Manual block active: reduce_only close orders are still permitted after unblock"
        stub.setCannedError(
            method: "POST", path: "/api/v2/brokers/orders",
            error: .httpError(statusCode: 423, message: detail)
        )
        do {
            _ = try await service.closeOrReduceBrokerPosition(target: longBroker, fraction: 1.0)
            XCTFail("Expected HTTP 423 error")
        } catch let err as APIError {
            XCTAssertEqual(err.userFacingMessage, detail)
            XCTAssertEqual(APIError.httpStatusCode(for: err), 423)
        }
    }

    // 8. Alert CRUD + optimistic toggle rollback + delete-on-success-only
    @MainActor
    func testAlertCRUDAndOptimisticRollback() async throws {
        XCTAssertEqual(IOSAlertCondition.allCases.count, 7)
        XCTAssertEqual(IOSAlertCondition.changePctAbove.unit, "%")
        XCTAssertEqual(IOSAlertCondition.drawdownAbove.unit, "%")
        XCTAssertEqual(IOSAlertCondition.priceAbove.unit, "")
        XCTAssertEqual(IOSAlertCondition.priceAbove.defaultThreshold(referencePrice: nil), 102, accuracy: 1e-9)

        let apiStub = StubNetworkClient()
        let api = IOSAlertAPI(client: apiStub)
        for (index, cond) in IOSAlertCondition.allCases.enumerated() {
            apiStub.enqueue(method: "POST", path: "/api/v2/alerts-v2", json: alertRuleJSON(id: 500 + index, enabled: true, condition: cond.rawValue))
            let created = try await api.createAlert(
                symbol: "btc/usdt",
                conditionType: cond.rawValue,
                threshold: 123.45,
                note: "n",
                channels: ["inbox"],
                cooldownMinutes: 45
            )
            XCTAssertEqual(created.conditionType, cond.rawValue)
        }
        let createCalls = apiStub.requests(method: "POST", path: "/api/v2/alerts-v2")
        XCTAssertEqual(createCalls.count, 7)
        for (index, call) in createCalls.enumerated() {
            let body = try XCTUnwrap(call.jsonBody)
            XCTAssertEqual(body["symbol"] as? String, "BTC/USDT")
            XCTAssertEqual(body["condition_type"] as? String, IOSAlertCondition.allCases[index].rawValue)
            XCTAssertEqual(body["threshold"] as? Double ?? 0, 123.45, accuracy: 1e-9)
            XCTAssertEqual(body["cooldown_minutes"] as? Int, 45)
            XCTAssertNotNil(body["channels"] as? [String])
            XCTAssertNotNil(body["note"] as? String)
        }

        // Toggle rollback on 403 and 422
        for code in [403, 422] {
            let stub = StubNetworkClient()
            let vm = OpportunitiesViewModel(client: stub, accountMode: .paper)
            let rule = try decode(IOSAlertRule.self, from: alertRuleJSON(id: 101, enabled: true))
            vm.alerts = [rule]
            stub.setCannedError(
                method: "PATCH", path: "/api/v2/alerts-v2/101",
                error: .httpError(statusCode: code, message: code == 403 ? "Viewer role cannot modify alerts" : "Threshold out of range")
            )
            let ok = await vm.toggleAlert(rule)
            XCTAssertFalse(ok)
            XCTAssertEqual(vm.alerts.first?.enabled, true, "Optimistic flip must roll back on HTTP \(code)")
            XCTAssertNotNil(vm.actionError)
            XCTAssertTrue(vm.actionError?.contains(code == 403 ? "Viewer role" : "Threshold out of range") == true)
            let patches = stub.requests(method: "PATCH", path: "/api/v2/alerts-v2/101")
            XCTAssertEqual(patches.count, 1)
            XCTAssertEqual(patches.first?.jsonBody?["enabled"] as? Bool, false)
        }

        // Toggle success replaces with server response
        let okStub = StubNetworkClient()
        let okVM = OpportunitiesViewModel(client: okStub, accountMode: .paper)
        let okRule = try decode(IOSAlertRule.self, from: alertRuleJSON(id: 101, enabled: true))
        okVM.alerts = [okRule]
        okStub.setCanned(method: "PATCH", path: "/api/v2/alerts-v2/101", json: alertRuleJSON(id: 101, enabled: false))
        let toggleOK = await okVM.toggleAlert(okRule)
        XCTAssertTrue(toggleOK)
        XCTAssertEqual(okVM.alerts.first?.enabled, false)
        XCTAssertNil(okVM.actionError)

        // Delete only on success
        let delStub = StubNetworkClient()
        let delVM = OpportunitiesViewModel(client: delStub, accountMode: .paper)
        delVM.alerts = [okRule]
        delStub.setCannedError(method: "DELETE", path: "/api/v2/alerts-v2/101", error: .httpError(statusCode: 500, message: "Delete failed"))
        let failDelete = await delVM.deleteAlert(okRule)
        XCTAssertFalse(failDelete)
        XCTAssertEqual(delVM.alerts.count, 1)
        XCTAssertNotNil(delVM.actionError)

        delStub.setCanned(method: "DELETE", path: "/api/v2/alerts-v2/101", json: #"{"status":"deleted"}"#)
        let okDelete = await delVM.deleteAlert(okRule)
        XCTAssertTrue(okDelete)
        XCTAssertTrue(delVM.alerts.isEmpty)
        XCTAssertNil(delVM.actionError)

        // Create prepends
        delStub.setCanned(method: "POST", path: "/api/v2/alerts-v2", json: alertRuleJSON(id: 202, enabled: true, condition: "rsi_below", symbol: "ETH/USDT"))
        let createdOK = await delVM.createAlert(symbol: "ETH/USDT", condition: .rsiBelow, threshold: 30)
        XCTAssertTrue(createdOK)
        XCTAssertEqual(delVM.alerts.first?.id, 202)
        XCTAssertEqual(delVM.alerts.first?.conditionType, "rsi_below")
    }

    // 9. Failure != fake empty; offline cache mode-scoped fallback
    @MainActor
    func testFailureIsNotFakeEmptyAndOfflineCacheFallback() async {
        let oppStub = StubNetworkClient()
        oppStub.setCannedError(method: "GET", path: "/api/v2/signals", error: .httpError(statusCode: 500, message: "Database timeout"))
        oppStub.setCanned(method: "GET", path: "/api/v2/alerts-v2", json: #"{"alerts":[],"total":0}"#)
        oppStub.setCanned(method: "GET", path: "/api/ai-research/runs", json: #"{"items":[]}"#)

        let oppVM = OpportunitiesViewModel(client: oppStub, accountMode: .paper)
        oppVM.activeSegment = .signals
        await oppVM.refresh(force: true)
        XCTAssertTrue(oppVM.hasLoadedOnce)
        XCTAssertTrue(oppVM.signals.isEmpty)
        XCTAssertNotNil(oppVM.sectionErrors["signals"])
        XCTAssertFalse(oppVM.shouldShowSignalsEmptyState, "Signals fetch failure must never render 'no signals' empty state")
        XCTAssertNotNil(oppVM.loadError)

        let snapshot = IOSPulseCacheSnapshot(
            accountMode: "paper",
            equity: 98765.5,
            dailyPnl: -120,
            unrealizedPnl: 340,
            openPositionsCount: 2,
            riskState: "cached_snapshot_state",
            savedAt: Date(timeIntervalSince1970: 1_700_000_000)
        )

        let offlineStub = StubNetworkClient()
        offlineStub.setCannedError(
            method: "GET", path: "/api/v2/brokers/paper/account",
            error: .networkError(URLError(.notConnectedToInternet))
        )
        offlineStub.setCanned(method: "GET", path: "/api/v2/signals/paper-positions", json: #"{"positions":[],"total":0}"#)

        let pulseVM = PulseViewModel(client: offlineStub, accountMode: .paper)
        pulseVM.loadCachedSnapshot = { mode in
            mode == .paper ? snapshot : nil
        }
        pulseVM.saveCachedSnapshot = { _ in }
        await pulseVM.refresh(force: true)

        XCTAssertEqual(pulseVM.sectionErrors["account"]?.isEmpty == false, true)
        XCTAssertTrue(pulseVM.usingCachedData)
        XCTAssertEqual(pulseVM.equity, 98765.5, accuracy: 1e-9)
        XCTAssertEqual(pulseVM.dailyPnl, -120, accuracy: 1e-9)
        XCTAssertEqual(pulseVM.unrealizedPnl, 340, accuracy: 1e-9)
        XCTAssertEqual(pulseVM.riskState, "cached_snapshot_state")
        XCTAssertNil(pulseVM.loadError)

        // Mismatched channel snapshot is rejected — never leak live cache into paper
        let wrongCacheVM = PulseViewModel(client: offlineStub, accountMode: .paper)
        wrongCacheVM.loadCachedSnapshot = { _ in
            IOSPulseCacheSnapshot(
                accountMode: "live", equity: 55555, dailyPnl: 0, unrealizedPnl: 0,
                openPositionsCount: 0, riskState: "normal", savedAt: Date()
            )
        }
        wrongCacheVM.saveCachedSnapshot = { _ in }
        await wrongCacheVM.refresh(force: true)
        XCTAssertFalse(wrongCacheVM.usingCachedData)
        XCTAssertNotNil(wrongCacheVM.loadError)
    }

    // 10. TokenRefreshCoordinator single-flight & rotation skip & failure callback
    func testTokenRefreshCoordinatorSingleFlightAndRotation() async throws {
        let coordinator = TokenRefreshCoordinator()
        let counter = StubRefreshCallCounter()
        let successBox = StubSuccessBox()

        let tokens = try await withThrowingTaskGroup(of: String.self) { group -> [String] in
            for _ in 0..<12 {
                group.addTask {
                    try await coordinator.token(
                        failedToken: "old-token",
                        currentToken: { "old-token" },
                        performRefresh: {
                            await counter.increment()
                            try await Task.sleep(nanoseconds: 30_000_000)
                            return TokenResponse(accessToken: "new-token", refreshToken: "r2", tokenType: "bearer")
                        },
                        onSuccess: { _ in successBox.increment() },
                        onFailure: {}
                    )
                }
            }
            var result: [String] = []
            for try await t in group { result.append(t) }
            return result
        }

        XCTAssertEqual(tokens.count, 12)
        XCTAssertTrue(tokens.allSatisfy { $0 == "new-token" })
        let callCount = await counter.calls
        XCTAssertEqual(callCount, 1, "Concurrent 401s must share one in-flight refresh")
        XCTAssertEqual(successBox.count(), 1)

        // Rotation skip: current token already rotated past failedToken
        let rotatedCounter = StubRefreshCallCounter()
        let skipped = try await coordinator.token(
            failedToken: "old-token",
            currentToken: { "already-rotated-token" },
            performRefresh: {
                await rotatedCounter.increment()
                return TokenResponse(accessToken: "should-not-be-used", refreshToken: "r", tokenType: "bearer")
            },
            onSuccess: { _ in },
            onFailure: {}
        )
        XCTAssertEqual(skipped, "already-rotated-token")
        let rotatedCalls = await rotatedCounter.calls
        XCTAssertEqual(rotatedCalls, 0)

        // Failure path invokes onFailure once
        let failureCoordinator = TokenRefreshCoordinator()
        let failBox = StubSuccessBox()
        do {
            _ = try await failureCoordinator.token(
                failedToken: "expired",
                currentToken: { "expired" },
                performRefresh: { throw APIError.httpError(statusCode: 401, message: "Refresh token expired") },
                onSuccess: { _ in },
                onFailure: { failBox.increment() }
            )
            XCTFail("Expected refresh failure to throw")
        } catch let err as APIError {
            XCTAssertEqual(APIError.httpStatusCode(for: err), 401)
        }
        XCTAssertEqual(failBox.count(), 1)
    }

    // 11. Order sizing math
    func testOrderSizingMath() {
        let plan = IOSOrderSizing.positionPlan(
            accountEquity: 100_000, riskPct: 1.0, entryPrice: 50_000, stopLoss: 49_000,
            takeProfit: 53_000, leverage: 5, market: "crypto"
        )
        XCTAssertEqual(plan.riskBudget, 1_000, accuracy: 1e-6)
        XCTAssertEqual(plan.qty, 1.0, accuracy: 1e-9)
        XCTAssertEqual(plan.notional, 50_000, accuracy: 1e-6)
        XCTAssertEqual(plan.margin, 10_000, accuracy: 1e-6)
        XCTAssertEqual(plan.stopDistancePct, 2.0, accuracy: 1e-9)
        XCTAssertEqual(plan.rewardRiskRatio ?? 0, 3.0, accuracy: 1e-9)

        let aShare = IOSOrderSizing.positionPlan(
            accountEquity: 100_000, riskPct: 2.0, entryPrice: 35, stopLoss: 32,
            takeProfit: nil, leverage: 1, market: "a_share"
        )
        XCTAssertEqual(aShare.riskBudget, 2_000, accuracy: 1e-6)
        XCTAssertEqual(aShare.qty, 600, accuracy: 1e-9, "A-share must round down to 100-share lots")
        XCTAssertEqual(aShare.notional, 21_000, accuracy: 1e-6)

        let capped = IOSOrderSizing.positionPlan(
            accountEquity: 10_000, riskPct: 10, entryPrice: 100, stopLoss: 99,
            takeProfit: nil, leverage: 2, market: "crypto"
        )
        XCTAssertEqual(capped.riskBudget, 1_000, accuracy: 1e-6)
        XCTAssertEqual(capped.qty, 200, accuracy: 1e-9, "Notional must be capped at equity * leverage")
        XCTAssertEqual(capped.notional, 20_000, accuracy: 1e-6)
        XCTAssertEqual(capped.margin, 10_000, accuracy: 1e-6)

        XCTAssertEqual(IOSOrderSizing.closeQuantity(positionQty: 0.123456789, fraction: 0.5, symbol: "BTC/USDT"), 0.06172839, accuracy: 1e-10)
        XCTAssertEqual(IOSOrderSizing.closeQuantity(positionQty: 0.5, fraction: 1.0, symbol: "BTC/USDT"), 0.5, accuracy: 1e-12)
        XCTAssertEqual(IOSOrderSizing.closeQuantity(positionQty: 250, fraction: 0.5, symbol: "300750.SZ"), 100, accuracy: 1e-9)
    }

    // Bonus: stateful stub client decodes every iOS API surface & supports core journeys end-to-end
    #if DEBUG
    @MainActor
    func testUITestStubClientDecodesAllDomainAPIs() async throws {
        let client = IOSUITestStubNetworkClient()
        let signalAPI = IOSSignalAPI(client: client)
        let brokerAPI = IOSBrokerAPI(client: client)
        let alertAPI = IOSAlertAPI(client: client)
        let deploymentAPI = IOSDeploymentAPI(client: client)
        let journalAPI = IOSJournalAPI(client: client)
        let researchAPI = IOSResearchAPI(client: client)
        let marketAPI = IOSMarketAPI(client: client)
        let riskAPI = APIRiskBFF(client: client)
        let emergencyAPI = APIEmergency(client: client)

        // Signals
        let signals = try await signalAPI.getSignals()
        XCTAssertFalse(signals.isEmpty)
        let detail = try await signalAPI.getSignal(id: IOSUITestStubNetworkClient.seedSignalId)
        XCTAssertEqual(detail.id, IOSUITestStubNetworkClient.seedSignalId)
        _ = try await signalAPI.observePaper(id: "b7c1e2f0-2222-4abc-8def-0123456789ab")
        let ticket = try await signalAPI.pushOrderTicket(id: IOSUITestStubNetworkClient.seedSignalId)
        XCTAssertEqual(ticket.sent, true)
        let auto = try await signalAPI.autoDiscover(market: "crypto", openPaper: false)
        XCTAssertNotNil(auto.createdCount)

        // Paper & broker accounts/positions/orders
        let account = try await brokerAPI.getPaperAccount()
        XCTAssertGreaterThan(account.equity, 0)
        let positionsBefore = try await brokerAPI.getPaperPositions(status: nil)
        let openBTC = positionsBefore.first { $0.id == "paper-pos-btc-001" }
        XCTAssertNotNil(openBTC)
        let closed = try await IOSPositionActionService(client: client).closePaperPosition(
            target: IOSPositionTarget.from(paper: try XCTUnwrap(openBTC))!
        )
        XCTAssertEqual(closed.status, "closed")
        let afterClose = try await brokerAPI.getPaperPositions(status: "open")
        XCTAssertFalse(afterClose.contains { $0.id == "paper-pos-btc-001" })

        try await IOSPositionActionService(client: client).cancelPaperPending(
            target: IOSPositionTarget(kind: .paperPending, id: "paper-pending-sol-003", symbol: "SOL/USDT", provider: "paper", side: "buy", qty: 1)
        )
        let pendingAfter = try await brokerAPI.getPaperPositions(status: "pending")
        XCTAssertFalse(pendingAfter.contains { $0.id == "paper-pending-sol-003" })

        let overview = try await brokerAPI.getBrokerOverview()
        XCTAssertFalse(overview.accounts.isEmpty)
        _ = try await brokerAPI.getBrokerStatus()
        _ = try await brokerAPI.getPositionSize(symbol: "BTC/USDT", side: "buy", entryPrice: 50_000, stopLoss: 49_000, takeProfit: 53_000, accountEquity: 100_000, riskPct: 1, leverage: 5)
        _ = try await brokerAPI.sendDailyDigest()

        // Live broker order close + cancel
        if let firstBrokerPos = overview.positions.first {
            _ = try await IOSPositionActionService(client: client).closeOrReduceBrokerPosition(target: IOSPositionTarget.from(broker: firstBrokerPos), fraction: 0.25)
        }
        let overviewAfter = try await brokerAPI.getBrokerOverview()
        if let openOrder = overviewAfter.orders.first(where: { IOSPositionTarget.isOpenBrokerOrder($0.status) }) {
            try await IOSPositionActionService(client: client).cancelBrokerOrder(target: IOSPositionTarget.from(order: openOrder))
        }

        // Alerts CRUD
        let alertsBefore = try await alertAPI.getAlerts()
        XCTAssertGreaterThanOrEqual(alertsBefore.count, 2)
        let created = try await alertAPI.createAlert(symbol: "SOL/USDT", conditionType: "price_below", threshold: 180)
        let toggled = try await alertAPI.setAlertEnabled(id: created.id, enabled: false)
        XCTAssertFalse(toggled.enabled)
        try await alertAPI.deleteAlert(id: created.id)

        // Deployments, runs, ledger
        let deployments = try await deploymentAPI.getDeployments()
        XCTAssertFalse(StrategyBotsViewModel.filterDeployments(deployments, mode: .paper).isEmpty)
        XCTAssertFalse(StrategyBotsViewModel.filterDeployments(deployments, mode: .live).isEmpty)
        _ = try await deploymentAPI.controlDeployment(id: 11, action: "pause")
        let runs = try await deploymentAPI.getStrategyRuns()
        XCTAssertFalse(runs.isEmpty)
        if let firstRun = runs.first {
            _ = try await deploymentAPI.getStrategyRunLedger(runId: firstRun.id)
        }

        // Journal & tag upsert
        let journal = try await journalAPI.getOverview(accountMode: "paper")
        let trade = try XCTUnwrap(journal.trades.first)
        _ = try await journalAPI.upsertTag(trade: trade, setupTag: "突破回踩", mistakeTags: [], notes: "unit test")

        // Research
        _ = try await researchAPI.getResearchRuns()
        let researchRun = try await researchAPI.launchAIResearch(symbol: "BTC/USDT", horizon: "short", autoExecute: true)
        XCTAssertEqual(researchRun.symbol, "BTC/USDT")

        // Market data & radar
        let candles = try await marketAPI.getCandles(symbol: "BTC/USDT", timeframe: "1d")
        XCTAssertFalse(candles.isEmpty)
        _ = try await marketAPI.getMarketTape()
        _ = try await marketAPI.getScannerSnapshot()
        _ = try await marketAPI.runMarketScan()
        _ = try await marketAPI.getRadar()
        _ = try await marketAPI.getNewsDigest()

        // Risk block / unblock / emergency stop
        let rules = try await riskAPI.getRiskRules()
        XCTAssertGreaterThan(rules.dailyLossLimit, 0)
        let blocked = try await riskAPI.blockNewEntries(reason: "unit_test")
        XCTAssertTrue(blocked.activeLocks.contains { $0.lock == "manual_block" })
        let riskBlocked = try await riskAPI.getOverview()
        XCTAssertTrue(riskBlocked.activeLocks.contains { $0.lock == "manual_block" })
        _ = try await riskAPI.unblock()
        let unblocked = try await riskAPI.getOverview()
        XCTAssertFalse(unblocked.activeLocks.contains { $0.lock == "manual_block" })

        let stopResult = try await emergencyAPI.emergencyStop(reason: "unit_test")
        XCTAssertFalse(stopResult.message.isEmpty)
        let emergencyOverview = try await riskAPI.getOverview()
        XCTAssertTrue(emergencyOverview.emergencyLocked)
        _ = try await emergencyAPI.emergencyResume(strategyRunId: "", reason: "unit_test")
        let resumedOverview = try await riskAPI.getOverview()
        XCTAssertFalse(resumedOverview.emergencyLocked)

        // Signal archive last
        _ = try await signalAPI.archiveSignal(id: "c8d2f3a1-3333-4abc-8def-0123456789ab")
    }
    #endif
}

private func XCTAssertThrowsErrorAsync(
    _ expression: @escaping () async throws -> Void,
    file: StaticString = #filePath,
    line: UInt = #line
) async {
    do {
        try await expression()
        XCTFail("Expected error to be thrown", file: file, line: line)
    } catch {
        // Expected
    }
}

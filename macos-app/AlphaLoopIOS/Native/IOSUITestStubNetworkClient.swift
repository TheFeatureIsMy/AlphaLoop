#if DEBUG
import Foundation

/// Stateful in-memory stub for UI tests, Xcode Previews and offline demos.
/// Implements every `mock:` requirement without ever invoking `mock` closures.
final class IOSUITestStubNetworkClient: NetworkClientProtocol, @unchecked Sendable {
    let baseURL: URL

    static let seedSignalId = "8d9b6c3a-1234-4abc-8def-0123456789ab"

    private let lock = NSLock()
    private var paperPositions: [[String: Any]] = []
    private var brokerPositions: [[String: Any]] = []
    private var brokerOrders: [[String: Any]] = []
    private var signals: [[String: Any]] = []
    private var alerts: [[String: Any]] = []
    private var deployments: [[String: Any]] = []
    private var runs: [[String: Any]] = []
    private var ledger: [[String: Any]] = []
    private var researchRuns: [[String: Any]] = []
    private var journalTrades: [[String: Any]] = []
    private var nextAlertId = 103
    private var nextOrderSeq = 1
    private var nextResearchId = 905
    private var language = "zh-CN"
    private var theme = "dark"
    private var manualBlocked = false
    private var manualReason = "ios_shield_manual"
    private var emergencyLocked = false

    init(baseURL: URL = URL(string: "http://127.0.0.1:8000")!) {
        self.baseURL = baseURL
        seed()
    }

    private struct ErasedEncodable: Encodable {
        let wrapped: any Encodable
        func encode(to encoder: Encoder) throws { try wrapped.encode(to: encoder) }
    }

    private static func bodyDictionary(_ body: (any Encodable)?) -> [String: Any] {
        guard let body,
              let data = try? JSONEncoder().encode(ErasedEncodable(wrapped: body)),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return [:] }
        return dict
    }

    private func jsonData(_ object: Any) throws -> Data {
        try JSONSerialization.data(withJSONObject: object, options: [.fragmentsAllowed])
    }

    private func httpError(_ code: Int, _ detail: Any) -> APIError {
        let payload: [String: Any] = ["detail": detail]
        let data = (try? jsonData(payload)) ?? Data()
        return APIError.httpError(
            statusCode: code,
            message: APIError.extractErrorMessage(from: data, statusCode: code)
        )
    }

    // MARK: - NetworkClientProtocol

    func get<T: Decodable>(_ endpoint: String, mock: @escaping @Sendable () -> T) async throws -> T {
        try decode(T.self, from: routeSync(method: "GET", endpoint: endpoint, body: [:]))
    }

    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try decode(T.self, from: routeSync(method: "POST", endpoint: endpoint, body: Self.bodyDictionary(body)))
    }

    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String], mock: @escaping @Sendable () -> T) async throws -> T {
        try decode(T.self, from: routeSync(method: "POST", endpoint: endpoint, body: formFields))
    }

    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try decode(T.self, from: routeSync(method: "PUT", endpoint: endpoint, body: Self.bodyDictionary(body)))
    }

    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try decode(T.self, from: routeSync(method: "PATCH", endpoint: endpoint, body: Self.bodyDictionary(body)))
    }

    func delete(_ endpoint: String, mock: @escaping @Sendable () -> Void) async throws {
        _ = try routeSync(method: "DELETE", endpoint: endpoint, body: [:])
    }

    private func decode<T: Decodable>(_ type: T.Type, from object: Any) throws -> T {
        let data = try jsonData(object)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }

    // MARK: - Synchronous Router (lock confined to sync context for Swift 6 safety)

    private func routeSync(method: String, endpoint: String, body: [String: Any]) throws -> Any {
        lock.lock()
        defer { lock.unlock() }

        let comps = URLComponents(string: "http://127.0.0.1" + endpoint)
        let path = (comps?.path ?? endpoint).removingPercentEncoding ?? (comps?.path ?? endpoint)
        var query: [String: String] = [:]
        for item in comps?.queryItems ?? [] { query[item.name] = item.value }
        let parts = path.split(separator: "/").map(String.init)

        switch (method, path) {
        case ("GET", "/health"):
            return ["status": "ok"]
        case ("POST", "/auth/login"):
            return ["access_token": "uitest-access-token", "refresh_token": "uitest-refresh-token", "token_type": "bearer"]
        case ("GET", "/auth/me"):
            return ["id": 1, "username": "QuantTrader", "email": "trader@alphaloop.io", "role": "owner", "is_active": true]
        case ("GET", "/auth/tenant"):
            return ["id": 1, "name": "AlphaLoop 量化工作室", "slug": "alpha-quant", "role": "owner", "plan": "pro"]
        case ("GET", "/auth/settings"):
            return settingsPayload()
        case ("PUT", "/auth/settings"):
            if let l = body["language"] as? String { language = l }
            if let t = body["theme"] as? String { theme = t }
            return settingsPayload()
        case ("POST", "/auth/ws-ticket"):
            return ["ticket": "uitest-ws-ticket"]
        default:
            break
        }

        if path == "/api/risk/overview" || path == "/api/v2/risk/overview", method == "GET" {
            return riskOverviewPayload()
        }
        if path == "/api/risk/rules" {
            if method == "PUT", let ks = body["kill_switch_active"] as? Bool {
                _ = ks
            }
            return riskRulesPayload()
        }
        if path == "/api/risk/block-new-entries", method == "POST" {
            manualBlocked = true
            manualReason = body["reason"] as? String ?? "manual"
            return ["status": "blocked", "active_locks": activeLocksPayload()]
        }
        if path == "/api/risk/unblock", method == "POST" {
            manualBlocked = false
            return ["status": "ok", "active_locks": activeLocksPayload()]
        }
        if path == "/api/v2/emergency/stop", method == "POST" {
            emergencyLocked = true
            return [
                "stopped_runs": ["run-paper-001"],
                "message": L10n.zh("已触发全局急停：策略运行已停止并锁定新开仓", en: "Emergency stop triggered: strategies halted and new entries locked"),
            ]
        }
        if path == "/api/v2/emergency/resume", method == "POST" {
            emergencyLocked = false
            return ["status": "resumed", "stopped_runs": [String](), "message": "resumed"]
        }

        if path.hasPrefix("/api/v2/signals") {
            return try handleSignals(method: method, path: path, parts: parts, query: query, body: body)
        }
        if path.hasPrefix("/api/v2/brokers") {
            return try handleBrokers(method: method, path: path, parts: parts, body: body)
        }
        if path.hasPrefix("/api/v2/alerts-v2") {
            return try handleAlerts(method: method, parts: parts, body: body)
        }
        if path.hasPrefix("/api/v2/execution/deployments") {
            return try handleDeployments(method: method, parts: parts, body: body)
        }
        if path == "/api/v2/strategy-runs", method == "GET" {
            return ["items": runs, "total": runs.count]
        }
        if parts.count == 5, parts[0] == "api", parts[1] == "v2", parts[2] == "strategy-runs", parts[4] == "ledger", method == "GET" {
            return ["items": ledger, "total": ledger.count]
        }
        if path == "/api/v2/journal/overview", method == "GET" {
            return journalOverviewPayload(mode: query["account_mode"] ?? "paper")
        }
        if path == "/api/v2/journal/entries", method == "POST" {
            return upsertJournalTag(body: body)
        }
        if path == "/api/ai-research/runs", method == "GET" {
            return ["items": researchRuns, "total": researchRuns.count]
        }
        if path == "/api/ai-research/v2/runs", method == "POST" {
            let sym = (body["symbol"] as? String ?? "BTC/USDT").uppercased()
            let item: [String: Any] = [
                "id": nextResearchId,
                "symbol": sym,
                "asset_type": "crypto",
                "status": "running",
                "rating": "BUY",
                "confidence": 0.81,
                "final_decision": "偏多结构延续，等待回踩确认入场",
                "provider": "openai",
                "model": "gpt-5",
                "created_at": isoNow(),
            ]
            nextResearchId += 1
            researchRuns.insert(item, at: 0)
            return item
        }
        if parts.count == 6, parts.prefix(4) == ["api", "ai-research", "v2", "runs"], parts[5] == "execute", method == "POST" {
            return ["status": "accepted", "accepted": true]
        }
        if path == "/api/v2/trace/candles", method == "GET" {
            let symbol = query["symbol"] ?? "BTC/USDT"
            let tf = query["timeframe"] ?? "15m"
            return ["symbol": symbol, "timeframe": tf, "candles": candlesPayload(symbol: symbol, timeframe: tf)]
        }
        if path == "/api/markets/tape", method == "GET" {
            return ["state": "live", "items": tapePayload()]
        }
        if path == "/api/v2/scanner/snapshot", method == "GET" {
            return scannerSnapshotPayload()
        }
        if path == "/api/v2/scanner/scan", method == "POST" {
            return scannerScanPayload(presetId: body["preset_id"] as? String ?? "volume_surge")
        }
        if path == "/api/v2/manipulation/radar" || path == "/api/manipulation/radar", method == "GET" {
            return radarPayload()
        }
        if path == "/api/v2/hotspots/ai-digest", method == "GET" {
            return newsDigestPayload()
        }

        throw httpError(404, "Stub route not implemented: \(method) \(path)")
    }

    // MARK: - Seed

    private func seed() {
        signals = [
            makeSignal(
                id: Self.seedSignalId,
                symbol: "BTC/USDT",
                direction: "long",
                confidence: 0.87,
                entry: 95800,
                sl: 93100,
                tp: 104500,
                thesis: "日线突破收敛三角后放量回踩确认，现货 ETF 连续三日净流入，资金费率维持中性偏低。",
                reasoning: "4h 结构高低点同步抬升，订单簿买盘深度占优；若站稳 96,800 则打开通往 104,500 的流动性真空区。",
                risk: "medium"
            ),
            makeSignal(
                id: "b7c1e2f0-2222-4abc-8def-0123456789ab",
                symbol: "ETH/USDT",
                direction: "long",
                confidence: 0.79,
                entry: 3380,
                sl: 3245,
                tp: 3780,
                thesis: "ETH/BTC 汇率见底回升，质押流入增加，L2 手续费收入回暖。",
                reasoning: "1h 级别 RSI 背离后收复均线簇，交易所净流出放大。",
                risk: "medium"
            ),
            makeSignal(
                id: "c8d2f3a1-3333-4abc-8def-0123456789ab",
                symbol: "SOL/USDT",
                direction: "short",
                confidence: 0.72,
                entry: 212.5,
                sl: 221.8,
                tp: 192.0,
                thesis: "Meme 板块热度退潮，链上活跃地址回落，前高假突破后放量回落。",
                reasoning: "资金费率极端正向后多头拥挤，跌破 210 将触发连环止盈。",
                risk: "high"
            ),
            makeSignal(
                id: "d9e3a4b2-4444-4abc-8def-0123456789ab",
                symbol: "NVDA",
                direction: "long",
                confidence: 0.76,
                entry: 141.2,
                sl: 136.5,
                tp: 152.0,
                thesis: "新一代数据中心 GPU 排产超预期，云厂商资本开支指引上调。",
                reasoning: "财报后跳空缺口未回补，机构大宗买入占比提升。",
                risk: "low"
            ),
        ]

        paperPositions = [
            [
                "id": "paper-pos-btc-001",
                "signal_id": Self.seedSignalId,
                "symbol": "BTC/USDT",
                "source_type": "ai_research",
                "side": "long",
                "entry_price": 94200.0,
                "current_price": 96480.0,
                "stop_loss": 91500.0,
                "take_profit": 102000.0,
                "size_usdt": 12000.0,
                "status": "open",
                "pnl_pct": 2.43,
                "pnl_usdt": 291.7,
                "opened_at": isoNow(),
            ],
            [
                "id": "paper-pos-eth-002",
                "signal_id": "b7c1e2f0-2222-4abc-8def-0123456789ab",
                "symbol": "ETH/USDT",
                "source_type": "ai_research",
                "side": "short",
                "entry_price": 3480.0,
                "current_price": 3380.0,
                "stop_loss": 3620.0,
                "take_profit": 3050.0,
                "size_usdt": 8000.0,
                "status": "open",
                "pnl_pct": 2.87,
                "pnl_usdt": 229.9,
                "opened_at": isoNow(),
            ],
            [
                "id": "paper-pending-sol-003",
                "signal_id": "c8d2f3a1-3333-4abc-8def-0123456789ab",
                "symbol": "SOL/USDT",
                "source_type": "limit_follow",
                "side": "long",
                "entry_price": 205.5,
                "current_price": 211.2,
                "stop_loss": 198.0,
                "take_profit": 232.0,
                "size_usdt": 3000.0,
                "status": "pending",
                "pnl_pct": 0.0,
                "pnl_usdt": 0.0,
                "opened_at": isoNow(),
            ],
        ]

        brokerPositions = [
            [
                "provider": "okx",
                "symbol": "BTC/USDT",
                "side": "long",
                "qty": 0.5,
                "avg_entry_price": 93100.0,
                "current_price": 96480.0,
                "unrealized_pnl": 1690.0,
                "market_value": 48240.0,
                "pos_side": "long",
                "mgn_mode": "cross",
                "lever": 3.0,
                "liq_price": 64200.0,
                "mode": "live",
            ],
            [
                "provider": "okx",
                "symbol": "ETH/USDT",
                "side": "short",
                "qty": 2.0,
                "avg_entry_price": 3510.0,
                "current_price": 3380.0,
                "unrealized_pnl": 260.0,
                "market_value": 6760.0,
                "pos_side": "short",
                "mgn_mode": "isolated",
                "lever": 5.0,
                "liq_price": 4010.0,
                "mode": "live",
            ],
        ]

        brokerOrders = [
            [
                "provider": "okx",
                "order_id": "ord-live-1001",
                "symbol": "SOL/USDT",
                "side": "buy",
                "order_type": "limit",
                "qty": 20.0,
                "filled_qty": 0.0,
                "limit_price": 198.5,
                "status": "open",
                "submitted_at": isoNow(),
                "td_mode": "cross",
                "pos_side": "net",
            ],
            [
                "provider": "okx",
                "order_id": "ord-live-0999",
                "symbol": "BTC/USDT",
                "side": "buy",
                "order_type": "market",
                "qty": 0.5,
                "filled_qty": 0.5,
                "limit_price": 93100.0,
                "status": "filled",
                "submitted_at": isoNow(),
            ],
        ]

        alerts = [
            [
                "id": 101,
                "symbol": "BTC/USDT",
                "condition_type": "price_above",
                "threshold": 100000.0,
                "enabled": true,
                "trigger_count": 0,
                "note": "突破十万整数关口提醒",
                "channels": ["inbox"],
                "cooldown_minutes": 30,
                "created_at": isoNow(),
            ],
            [
                "id": 102,
                "symbol": "ETH/USDT",
                "condition_type": "rsi_below",
                "threshold": 30.0,
                "enabled": false,
                "trigger_count": 2,
                "note": "超买回吐观察",
                "channels": ["inbox"],
                "cooldown_minutes": 60,
                "created_at": isoNow(),
            ],
        ]

        deployments = [
            [
                "id": 11,
                "name": "BTC 趋势突破 4H",
                "symbols": ["BTC/USDT"],
                "timeframe": "4h",
                "broker_provider": "paper",
                "execution_mode": "paper",
                "status": "running",
                "capital_budget": 20000.0,
                "risk_per_trade_pct": 1.0,
                "stop_loss_pct": 2.5,
                "take_profit_pct": 6.5,
                "last_signal": "long",
                "total_orders": 18,
                "realized_pnl": 1420.5,
                "unrealized_pnl": 291.7,
            ],
            [
                "id": 12,
                "name": "ETH 均值回归 1H",
                "symbols": ["ETH/USDT"],
                "timeframe": "1h",
                "broker_provider": "paper",
                "execution_mode": "paper",
                "status": "paused",
                "capital_budget": 12000.0,
                "risk_per_trade_pct": 0.8,
                "stop_loss_pct": 2.0,
                "take_profit_pct": 4.5,
                "last_signal": "flat",
                "total_orders": 31,
                "realized_pnl": -180.2,
                "unrealized_pnl": 0.0,
            ],
            [
                "id": 21,
                "name": "OKX 实盘趋势跟随",
                "symbols": ["BTC/USDT", "ETH/USDT"],
                "timeframe": "4h",
                "broker_provider": "okx",
                "execution_mode": "live",
                "status": "running",
                "capital_budget": 30000.0,
                "risk_per_trade_pct": 0.5,
                "stop_loss_pct": 2.2,
                "take_profit_pct": 5.8,
                "last_signal": "long",
                "total_orders": 9,
                "realized_pnl": 860.0,
                "unrealized_pnl": 1690.0,
            ],
            [
                "id": 22,
                "name": "券商模拟盘网格 (broker_demo)",
                "symbols": ["SOL/USDT"],
                "timeframe": "15m",
                "broker_provider": "okx",
                "execution_mode": "broker_demo",
                "status": "running",
                "capital_budget": 10000.0,
                "risk_per_trade_pct": 0.6,
                "total_orders": 42,
                "realized_pnl": 312.4,
                "unrealized_pnl": 0.0,
            ],
        ]

        runs = [
            ["id": "a1b2c3d4-1111-4abc-8def-0123456789ab", "mode": "paper", "status": "completed", "created_at": isoNow()],
            ["id": "a1b2c3d4-2222-4abc-8def-0123456789ab", "mode": "paper", "status": "completed", "created_at": isoNow()],
            ["id": "b2c3d4e5-3333-4abc-8def-0123456789ab", "mode": "live", "status": "completed", "created_at": isoNow()],
        ]
        ledger = [
            ["id": "ev-1", "event_type": "signal_generated", "source_system": "strategy_engine", "event_time": isoNow(), "normalized_payload": ["summary": "BTC/USDT 4h 动量共振信号生成，评分 87"]],
            ["id": "ev-2", "event_type": "risk_approved", "source_system": "risk_guard", "event_time": isoNow(), "normalized_payload": ["summary": "风控校验通过：单笔风险 1.0% R，组合敞口正常"]],
            ["id": "ev-3", "event_type": "order_filled", "source_system": "paper_broker", "event_time": isoNow(), "normalized_payload": ["summary": "模拟成交 BTC/USDT 买入 0.127 枚 @ 94,200"]],
        ]

        researchRuns = [
            ["id": 903, "symbol": "BTC/USDT", "asset_type": "crypto", "status": "completed", "rating": "看多", "confidence": 0.86, "final_decision": "突破回踩做多，目标 104,500，止损 93,100", "provider": "openai", "model": "gpt-5", "created_at": isoNow()],
            ["id": 902, "symbol": "ETH/USDT", "asset_type": "crypto", "status": "completed", "rating": "中性偏多", "confidence": 0.74, "final_decision": "等待 3,380 支撑确认后分批建仓", "provider": "anthropic", "model": "claude-sonnet", "created_at": isoNow()],
        ]

        journalTrades = [
            makeJournalTrade(ref: "paper-trade-01", mode: "paper", symbol: "BTC/USDT", side: "long", entry: 91800, exit: 95120, pnl: 434.5, pct: 3.62, setup: "突破回踩", mistakes: [], notes: "严格执行 1R 止损，止盈分批落袋。"),
            makeJournalTrade(ref: "paper-trade-02", mode: "paper", symbol: "SOL/USDT", side: "short", entry: 218.4, exit: 211.0, pnl: 162.0, pct: 3.39, setup: "假突破反转", mistakes: [], notes: "信号与资金费率共振。"),
            makeJournalTrade(ref: "paper-trade-03", mode: "paper", symbol: "ETH/USDT", side: "long", entry: 3560, exit: 3492, pnl: -118.4, pct: -1.91, setup: "追高入场", mistakes: ["FOMO 追高", "未等回踩"], notes: "未等待 15m 结构确认提前入场，下次严格按 trigger 执行。"),
            makeJournalTrade(ref: "live-trade-01", mode: "live", symbol: "BTC/USDT", side: "long", entry: 90200, exit: 94850, pnl: 1245.0, pct: 5.16, setup: "日线趋势延续", mistakes: [], notes: "实盘小仓验证信号，滑点可控。"),
            makeJournalTrade(ref: "live-trade-02", mode: "live", symbol: "DOGE/USDT", side: "short", entry: 0.42, exit: 0.436, pnl: -86.5, pct: -3.8, setup: "逆势摸顶", mistakes: ["逆势交易"], notes: "避免在强动量中左侧做空。"),
        ]
    }

    private func makeSignal(
        id: String,
        symbol: String,
        direction: String,
        confidence: Double,
        entry: Double,
        sl: Double,
        tp: Double,
        thesis: String,
        reasoning: String,
        risk: String
    ) -> [String: Any] {
        [
            "id": id,
            "symbol": symbol,
            "direction": direction,
            "status": "active",
            "score": confidence * 100,
            "confidence": confidence,
            "source_type": "ai_research",
            "timeframe": "4h",
            "thesis": thesis,
            "reasoning": reasoning,
            "risk_level": risk,
            "created_at": isoNow(),
            "can_live_trade": true,
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "trigger_condition": ["type": "price_break", "level": entry * 1.01, "confirm_bars": 2],
            "current_state": ["last_price": entry * 1.006, "rsi_14": 58.4, "funding_rate_pct": 0.01],
            "evidence": [
                ["id": "\(id)-ev1", "evidence_type": "technical_structure", "evidence_ref": "4h", "evidence_payload": ["summary": "4h 突破下降趋势线并放量站稳均线簇"], "quality_score": 0.88],
                ["id": "\(id)-ev2", "evidence_type": "onchain_flow", "evidence_ref": "spot_netflow", "evidence_payload": ["summary": "过去 24h 交易所净流出显著，现货买盘承接强"], "quality_score": 0.82],
                ["id": "\(id)-ev3", "evidence_type": "sentiment", "evidence_ref": "social_heat", "summary": "社交平台讨论热度上升但未达极端贪婪区间", "quality_score": 0.71],
            ],
            "lifecycle_events": [
                ["id": "\(id)-lc1", "event_type": "created", "to_status": "active", "reason": "AI 多因子融合评分触发", "created_at": isoNow()],
            ],
        ]
    }

    private func makeJournalTrade(
        ref: String,
        mode: String,
        symbol: String,
        side: String,
        entry: Double,
        exit: Double,
        pnl: Double,
        pct: Double,
        setup: String,
        mistakes: [String],
        notes: String
    ) -> [String: Any] {
        [
            "trade_ref": ref,
            "account_mode": mode,
            "symbol": symbol,
            "side": side,
            "entry_price": entry,
            "exit_price": exit,
            "pnl_usd": pnl,
            "pnl_pct": pct,
            "r_multiple": pct / 2.0,
            "setup_tag": setup,
            "mistake_tags": mistakes,
            "notes": notes,
            "closed_at": isoNow(),
        ]
    }

    // MARK: - Signals

    private func handleSignals(method: String, path: String, parts: [String], query: [String: String], body: [String: Any]) throws -> Any {
        if path == "/api/v2/signals/paper-positions", method == "GET" {
            let statusFilter = query["status"]?.lowercased()
            let list = paperPositions.filter { pos in
                guard let sf = statusFilter, !sf.isEmpty, sf != "all" else { return true }
                return (pos["status"] as? String)?.lowercased() == sf
            }
            return ["positions": list, "total": list.count]
        }
        if path == "/api/v2/signals", method == "GET" {
            var list = signals.filter { ($0["status"] as? String) != "archived" }
            if let sym = query["symbol"], !sym.isEmpty {
                let needle = sym.uppercased().replacingOccurrences(of: "-", with: "/")
                list = list.filter { ($0["symbol"] as? String ?? "").uppercased().replacingOccurrences(of: "-", with: "/") == needle }
            }
            if let dir = query["direction"], !dir.isEmpty {
                list = list.filter { ($0["direction"] as? String) == dir.lowercased() }
            }
            return list
        }
        if path == "/api/v2/signals/auto-discover", method == "POST" {
            let newSignal = makeSignal(
                id: UUID().uuidString.lowercased(),
                symbol: "ARB/USDT",
                direction: "long",
                confidence: 0.78,
                entry: 1.18,
                sl: 1.09,
                tp: 1.36,
                thesis: "L2 板块资金轮动加速，ARB 突破周线级别底部平台。",
                reasoning: "链上桥接资金净流入连续 5 日为正，生态 TVL 创新高。",
                risk: "medium"
            )
            signals.insert(newSignal, at: 0)
            var opened = 0
            if body["open_paper"] as? Bool == true {
                paperPositions.append(makePaperPositionFromSignal(newSignal, sizeUsdt: 1000, forceOpen: true))
                opened = 1
            }
            return ["created_count": 1, "paper_opened": opened, "signals": [newSignal]]
        }
        guard parts.count >= 4, parts[0] == "api", parts[1] == "v2", parts[2] == "signals" else {
            throw httpError(404, "Unknown signals route \(method) \(path)")
        }
        let signalId = parts[3]

        if parts.count == 4, method == "GET" {
            guard let sig = signals.first(where: { ($0["id"] as? String) == signalId }) else {
                throw httpError(404, "Signal \(signalId) not found")
            }
            return sig
        }

        if parts.count == 5 {
            switch (parts[4], method) {
            case ("close-paper", "POST"):
                guard let idx = paperPositions.firstIndex(where: {
                    let matchSignal = ($0["signal_id"] as? String) == signalId
                    let matchId = ($0["id"] as? String) == signalId
                    let isOpen = ($0["status"] as? String) == "open"
                    return isOpen && (matchSignal || matchId)
                }) else {
                    throw httpError(404, "No open paper position for signal \(signalId)")
                }
                var pos = paperPositions[idx]
                let current = pos["current_price"] as? Double ?? pos["entry_price"] as? Double ?? 0
                pos["status"] = "closed"
                pos["exit_price"] = current
                pos["exit_reason"] = body["reason"] as? String ?? "manual_close"
                pos["closed_at"] = isoNow()
                paperPositions[idx] = pos
                return pos
            case ("observe-paper", "POST"):
                guard let idx = signals.firstIndex(where: { ($0["id"] as? String) == signalId }) else {
                    throw httpError(404, "Signal \(signalId) not found")
                }
                let size = body["size_usdt"] as? Double ?? 1000
                if !paperPositions.contains(where: { ($0["signal_id"] as? String) == signalId && ($0["status"] as? String) == "open" }) {
                    paperPositions.insert(makePaperPositionFromSignal(signals[idx], sizeUsdt: size, forceOpen: true), at: 0)
                }
                signals[idx]["status"] = "paper_observing"
                return signals[idx]
            case ("archive", "POST"):
                guard let idx = signals.firstIndex(where: { ($0["id"] as? String) == signalId }) else {
                    throw httpError(404, "Signal \(signalId) not found")
                }
                signals[idx]["status"] = "archived"
                return signals[idx]
            case ("push-order-ticket", "POST"):
                guard let sig = signals.first(where: { ($0["id"] as? String) == signalId }) else {
                    throw httpError(404, "Signal \(signalId) not found")
                }
                let entry = sig["entry_price"] as? Double ?? 0
                let isShort = (sig["direction"] as? String) == "short"
                return [
                    "sent": true,
                    "inbox_recorded": true,
                    "ticket": [
                        "symbol": sig["symbol"] as? String ?? "",
                        "market_label": "Crypto 永续",
                        "side_label": isShort ? "做空 Sell" : "做多 Buy",
                        "limit_price": entry,
                        "reference_price": entry,
                        "stop_loss": sig["stop_loss"] as? Double ?? 0,
                        "take_profit": sig["take_profit"] as? Double ?? 0,
                        "qty_label": "按 1% 风险定仓",
                        "currency_symbol": "$",
                        "estimated_amount": 1000.0,
                    ],
                ]
            default:
                break
            }
        }
        throw httpError(404, "Unknown signal subroute \(method) \(path)")
    }

    private func makePaperPositionFromSignal(_ sig: [String: Any], sizeUsdt: Double, forceOpen: Bool) -> [String: Any] {
        let isShort = (sig["direction"] as? String) == "short"
        let entry = sig["entry_price"] as? Double ?? 100
        return [
            "id": UUID().uuidString,
            "signal_id": sig["id"] as? String ?? "",
            "symbol": sig["symbol"] as? String ?? "",
            "source_type": "signal_follow",
            "side": isShort ? "short" : "long",
            "entry_price": entry,
            "current_price": entry,
            "stop_loss": sig["stop_loss"] as? Double ?? 0,
            "take_profit": sig["take_profit"] as? Double ?? 0,
            "size_usdt": sizeUsdt,
            "status": forceOpen ? "open" : "pending",
            "pnl_pct": 0.0,
            "pnl_usdt": 0.0,
            "opened_at": isoNow(),
        ]
    }

    // MARK: - Brokers

    private func handleBrokers(method: String, path: String, parts: [String], body: [String: Any]) throws -> Any {
        switch (method, path) {
        case ("GET", "/api/v2/brokers/paper/account"):
            return paperAccountPayload()
        case ("GET", "/api/v2/brokers/overview"):
            return [
                "accounts": [
                    ["provider": "okx", "mode": "live", "account_id": "okx-main", "currency": "USDT", "equity": 58240.75, "cash": 31200.0, "buying_power": 62400.0, "status": "online"],
                    ["provider": "binance", "mode": "demo", "account_id": "bn-demo", "currency": "USDT", "equity": 25000.0, "cash": 25000.0, "buying_power": 25000.0, "status": "demo"],
                ],
                "positions": brokerPositions,
                "orders": brokerOrders,
                "errors": [],
            ]
        case ("GET", "/api/v2/brokers/status"):
            return [
                "market_capabilities": [
                    ["market_id": "crypto", "label": "加密货币", "auto_trade_supported": true, "has_auto_broker": true, "active_mode": "live", "mode_label": "实盘 OKX", "currency_symbol": "$"],
                    ["market_id": "a_share", "label": "A 股", "auto_trade_supported": false, "has_auto_broker": false, "active_mode": "ticket", "mode_label": "挂单票推送", "currency_symbol": "¥"],
                ],
            ]
        case ("POST", "/api/v2/brokers/position-size"):
            let entry = body["entry_price"] as? Double ?? 0
            let sl = body["stop_loss"] as? Double ?? 0
            let tp = body["take_profit"] as? Double
            let equity = body["account_equity"] as? Double ?? 10000
            let riskPct = body["risk_pct"] as? Double ?? 1.0
            let lev = body["leverage"] as? Double ?? 1.0
            let dist = abs(entry - sl)
            let qty = dist > 0 ? (equity * riskPct / 100.0) / dist : 0
            let rr = tp.map { dist > 0 ? abs($0 - entry) / dist : 0 }
            var result: [String: Any] = [
                "symbol": body["symbol"] as? String ?? "",
                "market": "crypto",
                "side": body["side"] as? String ?? "buy",
                "entry_price": entry,
                "stop_loss": sl,
                "risk_budget": equity * riskPct / 100.0,
                "stop_distance_pct": entry > 0 ? dist / entry * 100 : 0,
                "recommended_qty": qty,
                "notional_value": qty * entry,
                "equity_utilization_pct": equity > 0 ? (qty * entry / equity * 100) : 0,
                "leverage": lev,
                "lot_rule": "crypto step 0.00000001",
                "warnings": [],
            ]
            if let tp { result["take_profit"] = tp }
            if let rr { result["reward_risk_ratio"] = rr }
            return result
        case ("POST", "/api/v2/brokers/signal-push/send-digest"):
            return ["status": "ok", "sent": true, "message": "每日摘要已推送"]
        case ("POST", "/api/v2/brokers/orders"):
            return try placeBrokerOrder(body)
        default:
            break
        }

        if method == "DELETE", parts.count == 6, parts.prefix(4) == ["api", "v2", "brokers", "orders"], parts[4] == "paper" {
            let posId = parts[5]
            paperPositions.removeAll { ($0["id"] as? String) == posId }
            return ["status": "cancelled"]
        }
        if method == "DELETE", parts.count == 6, parts.prefix(4) == ["api", "v2", "brokers", "orders"] {
            let orderId = parts[5]
            brokerOrders.removeAll { ($0["order_id"] as? String) == orderId }
            return ["status": "cancelled"]
        }

        throw httpError(404, "Unknown broker route \(method) \(path)")
    }

    private func placeBrokerOrder(_ body: [String: Any]) throws -> [String: Any] {
        let symbol = ((body["symbol"] as? String) ?? "").uppercased()
        guard !symbol.isEmpty else { throw httpError(422, "symbol is required") }
        let side = ((body["side"] as? String) ?? "buy").lowercased()
        let qty = body["qty"] as? Double ?? 0
        let orderType = (body["order_type"] as? String ?? "market").lowercased()
        let limitPrice = body["limit_price"] as? Double
        let provider = (body["provider_name"] as? String ?? "paper").lowercased()
        let reduceOnly = body["reduce_only"] as? Bool ?? false
        let orderId = "ord-stub-\(nextOrderSeq)"
        nextOrderSeq += 1

        if reduceOnly {
            let targetIsShort = side == "buy"
            for idx in brokerPositions.indices.reversed() {
                let pos = brokerPositions[idx]
                let posSymbol = (pos["symbol"] as? String ?? "").uppercased()
                let posSide = (pos["pos_side"] as? String ?? pos["side"] as? String ?? "long").lowercased()
                let isShortPos = posSide == "short"
                guard posSymbol == symbol, isShortPos == targetIsShort else { continue }
                let remaining = (pos["qty"] as? Double ?? 0) - qty
                if remaining <= max(1e-8, (pos["qty"] as? Double ?? 1) * 0.001) {
                    brokerPositions.remove(at: idx)
                } else {
                    brokerPositions[idx]["qty"] = remaining
                }
            }
            return ["order_id": orderId, "status": "filled", "provider": provider]
        }

        if provider == "paper" {
            let refPrice = limitPrice ?? (signals.first(where: { ($0["symbol"] as? String) == symbol })?["entry_price"] as? Double) ?? 100
            let sl = body["stop_loss"] as? Double ?? refPrice * (side == "sell" ? 1.03 : 0.97)
            let tp = body["take_profit"] as? Double ?? refPrice * (side == "sell" ? 0.92 : 1.08)
            let status = orderType == "limit" ? "pending" : "open"
            let pos: [String: Any] = [
                "id": UUID().uuidString,
                "symbol": symbol,
                "source_type": "manual_order",
                "side": side == "sell" ? "short" : "long",
                "entry_price": refPrice,
                "current_price": refPrice,
                "stop_loss": sl,
                "take_profit": tp,
                "size_usdt": qty * refPrice,
                "status": status,
                "pnl_pct": 0.0,
                "pnl_usdt": 0.0,
                "opened_at": isoNow(),
            ]
            paperPositions.insert(pos, at: 0)
            return ["order_id": orderId, "status": status == "pending" ? "open" : "filled", "provider": "paper"]
        }

        brokerOrders.insert([
            "provider": provider,
            "order_id": orderId,
            "symbol": symbol,
            "side": side,
            "order_type": orderType,
            "qty": qty,
            "filled_qty": orderType == "market" ? qty : 0,
            "limit_price": limitPrice ?? 0,
            "status": orderType == "market" ? "filled" : "open",
            "submitted_at": isoNow(),
        ], at: 0)
        return ["order_id": orderId, "status": orderType == "market" ? "filled" : "open", "provider": provider]
    }

    private func paperAccountPayload() -> [String: Any] {
        let open = paperPositions.filter { ($0["status"] as? String) == "open" }
        let pending = paperPositions.filter { ($0["status"] as? String) == "pending" }
        let upnl = open.reduce(0.0) { $0 + (($1["pnl_usdt"] as? Double) ?? 0) }
        let used = open.reduce(0.0) { $0 + (($1["size_usdt"] as? Double) ?? 0) }
        return [
            "provider": "paper",
            "mode": "paper",
            "currency": "USDT",
            "starting_equity": 100000.0,
            "equity": 104850.5 + upnl,
            "cash": max(0, 104850.5 - used),
            "buying_power": 209701.0,
            "used_margin": used,
            "frozen_margin": 0.0,
            "realized_pnl": 4850.5,
            "unrealized_pnl": upnl,
            "total_pnl": 4850.5 + upnl,
            "open_count": open.count,
            "pending_count": pending.count,
            "closed_count": 18,
            "win_rate_pct": 63.6,
        ]
    }

    // MARK: - Alerts

    private func handleAlerts(method: String, parts: [String], body: [String: Any]) throws -> Any {
        if method == "GET", parts.count == 3 {
            return ["alerts": alerts, "total": alerts.count]
        }
        if method == "POST", parts.count == 3 {
            let sym = ((body["symbol"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
            guard !sym.isEmpty else { throw httpError(422, "symbol must not be empty") }
            guard let threshold = body["threshold"] as? Double, threshold.isFinite else {
                throw httpError(422, "threshold must be a number")
            }
            let rule: [String: Any] = [
                "id": nextAlertId,
                "symbol": sym,
                "condition_type": body["condition_type"] as? String ?? "price_above",
                "threshold": threshold,
                "enabled": true,
                "trigger_count": 0,
                "note": body["note"] as? String ?? "",
                "channels": body["channels"] as? [String] ?? ["inbox"],
                "cooldown_minutes": body["cooldown_minutes"] as? Int ?? 30,
                "created_at": isoNow(),
            ]
            nextAlertId += 1
            alerts.insert(rule, at: 0)
            return rule
        }
        if parts.count == 4, let id = Int(parts[3]), let idx = alerts.firstIndex(where: { ($0["id"] as? Int) == id }) {
            if method == "PATCH" {
                if let enabled = body["enabled"] as? Bool { alerts[idx]["enabled"] = enabled }
                return alerts[idx]
            }
            if method == "DELETE" {
                alerts.remove(at: idx)
                return ["status": "deleted"]
            }
        }
        throw httpError(404, "Alert not found or unsupported method \(method)")
    }

    // MARK: - Deployments

    private func handleDeployments(method: String, parts: [String], body: [String: Any]) throws -> Any {
        if method == "GET", parts.count == 4 {
            return ["deployments": deployments]
        }
        if method == "POST", parts.count == 6, let id = Int(parts[4]), let idx = deployments.firstIndex(where: { ($0["id"] as? Int) == id }) {
            let action = parts[5]
            guard IOSDeploymentAPI.allowedActions.contains(action) else {
                throw httpError(422, "Unsupported action \(action)")
            }
            switch action {
            case "pause": deployments[idx]["status"] = "paused"
            case "resume": deployments[idx]["status"] = "running"
            case "stop": deployments[idx]["status"] = "stopped"
            case "run-now": deployments[idx]["last_evaluated_at"] = isoNow()
            default: break
            }
            _ = body
            return ["deployment": deployments[idx], "action": action, "status": deployments[idx]["status"] ?? ""]
        }
        throw httpError(404, "Deployment route not found")
    }

    // MARK: - Payload Builders

    private func settingsPayload() -> [String: Any] {
        [
            "id": 1,
            "user_id": 1,
            "theme": theme,
            "language": language,
            "notifications_enabled": true,
            "default_exchange": "okx",
            "default_market": "crypto",
            "risk_tolerance": "moderate",
        ]
    }

    private func activeLocksPayload() -> [[String: Any]] {
        var locks: [[String: Any]] = []
        if manualBlocked {
            locks.append(["lock": "manual_block", "reason": manualReason, "tenant_id": 1])
        }
        if emergencyLocked {
            locks.append(["lock": "emergency_stop", "reason": "ios_manual_emergency_stop", "tenant_id": 1])
        }
        return locks
    }

    private func riskOverviewPayload() -> [String: Any] {
        [
            "state": emergencyLocked ? "emergency_locked" : (manualBlocked ? "restricted" : "normal"),
            "reason_codes": manualBlocked ? ["manual_block"] : [],
            "account_state": "normal",
            "emergency_locked": emergencyLocked,
            "active_locks": activeLocksPayload(),
            "available_actions": [
                ["type": "block_new_entries", "enabled": true, "label": "禁止新开仓", "confirm_required": true],
            ],
            "guards": [
                ["key": "daily_loss", "label": "日亏损护栏", "current_value": 0.8, "limit_value": 3.0, "remaining_pct": 0.73, "status": "healthy", "reason_codes": []],
                ["key": "max_drawdown", "label": "最大回撤护栏", "current_value": 2.4, "limit_value": 12.0, "remaining_pct": 0.80, "status": "healthy", "reason_codes": []],
                ["key": "consecutive_losses", "label": "连续亏损熔断", "current_value": 1, "limit_value": 5, "remaining_pct": 0.80, "status": "healthy", "reason_codes": []],
                ["key": "correlation_exposure", "label": "相关性敞口", "current_value": 0.68, "limit_value": 0.85, "remaining_pct": 0.20, "status": "warning", "reason_codes": ["correlation_elevated"]],
            ],
        ]
    }

    private func riskRulesPayload() -> [String: Any] {
        [
            "daily_loss_limit": 3.0,
            "weekly_loss_limit": 7.5,
            "consecutive_losses_limit": 5,
            "max_drawdown": 12.0,
            "correlation_threshold": 0.85,
            "kill_switch": ["threshold": 15.0, "active": emergencyLocked],
        ]
    }

    private func journalOverviewPayload(mode: String) -> [String: Any] {
        let normalized = mode.lowercased() == "live" ? "live" : "paper"
        let trades = journalTrades.filter { ($0["account_mode"] as? String) == normalized }
        let realized = trades.reduce(0.0) { $0 + (($1["pnl_usd"] as? Double) ?? 0) }
        let wins = trades.filter { (($0["pnl_usd"] as? Double) ?? 0) > 0 }.count
        let baseEquity = normalized == "paper" ? 104850.5 : 83240.75
        let winRate = trades.isEmpty ? 0 : Double(wins) / Double(trades.count) * 100.0

        var curve: [[String: Any]] = []
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        let cal = Calendar.current
        let now = Date()
        for i in 0..<30 {
            guard let d = cal.date(byAdding: .day, value: i - 29, to: now) else { continue }
            let step = Double(i)
            let v = baseEquity - 4200 + step * 140 + sin(step * 0.7) * 380
            curve.append([
                "date": df.string(from: d),
                "total_equity_usd": v,
                "paper_equity_usd": normalized == "paper" ? v : v * 0.6,
                "broker_equity_usd": normalized == "live" ? v : v * 0.4,
                "daily_pnl_usd": 120 + cos(step) * 90,
                "drawdown_pct": 1.8 + abs(sin(step * 0.4)) * 1.2,
            ])
        }

        return [
            "summary": [
                "total_equity_usd": baseEquity,
                "broker_equity_usd": normalized == "live" ? baseEquity : baseEquity * 0.4,
                "paper_equity_usd": normalized == "paper" ? baseEquity : baseEquity * 0.6,
                "daily_pnl_usd": 286.4,
                "drawdown_pct": 2.4,
                "closed_trades": trades.count,
                "win_rate_pct": winRate,
                "total_realized_pnl_usd": realized,
            ],
            "equity_curve": curve,
            "calendar_pnl": [],
            "trades": trades,
        ]
    }

    private func upsertJournalTag(body: [String: Any]) -> [String: Any] {
        let ref = body["trade_ref"] as? String ?? ""
        if let idx = journalTrades.firstIndex(where: { ($0["trade_ref"] as? String) == ref }) {
            journalTrades[idx]["setup_tag"] = body["setup_tag"] ?? NSNull()
            journalTrades[idx]["mistake_tags"] = body["mistake_tags"] as? [String] ?? []
            journalTrades[idx]["notes"] = body["notes"] as? String ?? ""
        }
        return ["status": "ok", "trade_ref": ref]
    }

    private func basePrice(for symbol: String) -> Double {
        let s = symbol.uppercased()
        if s.contains("BTC") { return 96480 }
        if s.contains("ETH") { return 3380 }
        if s.contains("SOL") { return 211.2 }
        if s.contains("NVDA") { return 141.2 }
        if s.contains("DOGE") { return 0.42 }
        return 100
    }

    private func candlesPayload(symbol: String, timeframe: String) -> [[String: Any]] {
        let tfSeconds: Int
        switch timeframe {
        case "1m": tfSeconds = 60
        case "5m": tfSeconds = 300
        case "1h": tfSeconds = 3600
        case "4h": tfSeconds = 14_400
        case "12h": tfSeconds = 43_200
        case "1d": tfSeconds = 86_400
        default: tfSeconds = 900
        }
        let endPrice = basePrice(for: symbol)
        let step = endPrice * 0.0025
        let nowBucket = Int(Date().timeIntervalSince1970) / tfSeconds * tfSeconds
        var bars: [[String: Any]] = []
        var close = endPrice * 0.94
        for i in 0..<120 {
            let t = nowBucket - (119 - i) * tfSeconds
            let wave = sin(Double(i) * 0.35) * step * 1.8 + cos(Double(i) * 0.13) * step
            let open = close
            close = min(endPrice * 1.05, max(endPrice * 0.9, open + wave * 0.45 + step * 0.22))
            let high = max(open, close) + step * (0.4 + abs(sin(Double(i))) * 0.8)
            let low = min(open, close) - step * (0.4 + abs(cos(Double(i))) * 0.8)
            let finalClose = i == 119 ? endPrice : close
            let finalOpen = open
            bars.append([
                "time": t,
                "open": finalOpen,
                "high": max(high, finalOpen, finalClose),
                "low": min(low, finalOpen, finalClose),
                "close": finalClose,
                "volume": 1200 + Double(i % 17) * 85,
            ])
        }
        return bars
    }

    private func tapePayload() -> [[String: Any]] {
        [
            ["symbol": "BTC/USDT", "last": 96480.0, "change_pct": 3.42],
            ["symbol": "ETH/USDT", "last": 3380.0, "change_pct": 2.15],
            ["symbol": "SOL/USDT", "last": 211.2, "change_pct": -1.86],
            ["symbol": "NVDA", "last": 141.2, "change_pct": 1.64],
            ["symbol": "ARB/USDT", "last": 1.18, "change_pct": 6.8],
        ]
    }

    private func scannerSnapshotPayload() -> [String: Any] {
        [
            "market_id": "crypto",
            "source_mode": "live_scan",
            "total_pairs": 420,
            "l0_eligible_pairs": 96,
            "breadth": ["advancers": 68, "decliners": 24, "unchanged": 4, "advance_ratio_pct": 70.8],
            "items": [
                ["symbol": "PEPE/USDT", "sector_name": "Meme", "price": 0.0000118, "change_24h_pct": 18.4, "quote_volume_24h": 4.2e8, "direction": "long", "score": 91.0],
                ["symbol": "ARB/USDT", "sector_name": "Layer2", "price": 1.18, "change_24h_pct": 6.8, "quote_volume_24h": 2.1e8, "direction": "long", "score": 86.0],
                ["symbol": "BTC/USDT", "sector_name": "Layer1", "price": 96480.0, "change_24h_pct": 3.42, "quote_volume_24h": 3.8e9, "direction": "long", "score": 88.0],
                ["symbol": "ETH/USDT", "sector_name": "Layer1", "price": 3380.0, "change_24h_pct": 2.15, "quote_volume_24h": 2.4e9, "direction": "long", "score": 82.0],
                ["symbol": "SOL/USDT", "sector_name": "Layer1", "price": 211.2, "change_24h_pct": -1.86, "quote_volume_24h": 1.9e9, "direction": "short", "score": 76.0],
            ],
        ]
    }

    private func scannerScanPayload(presetId: String) -> [String: Any] {
        [
            "preset_id": presetId,
            "market_id": "crypto",
            "hits": [
                ["id": "hit-1", "symbol": "PEPE/USDT", "preset_id": presetId, "sector_name": "Meme", "direction": "long", "score": 93.5, "last": 0.0000118, "change_24h_pct": 18.4, "tags": ["放量突破", "资金净流入"], "signal_id": Self.seedSignalId, "detected_at": isoNow(), "reason": "15m 成交量放大 4.2 倍突破平台", "summary": "15m 成交量放大 4.2 倍突破平台"],
                ["id": "hit-2", "symbol": "ARB/USDT", "preset_id": presetId, "sector_name": "Layer2", "direction": "long", "score": 87.2, "last": 1.18, "change_24h_pct": 6.8, "tags": ["趋势加速"], "signal_id": "b7c1e2f0-2222-4abc-8def-0123456789ab", "detected_at": isoNow(), "summary": "L2 板块联动走强，OBV 创阶段新高"],
            ],
        ]
    }

    private func radarPayload() -> [String: Any] {
        [
            "active_cases": [
                ["id": "radar-case-1", "symbol": "TRB/USDT", "manipulation_type": "pump_dump", "lifecycle_stage": "distribution", "confidence": 0.84, "trading_signal_action": "avoid_long"],
                ["id": "radar-case-2", "symbol": "PEPE/USDT", "manipulation_type": "wash_trading", "lifecycle_stage": "detected", "confidence": 0.61, "trading_signal_action": "reduce_size"],
            ],
            "total_active": 2,
            "high_risk_symbols": ["TRB/USDT", "PEPE/USDT"],
        ]
    }

    private func newsDigestPayload() -> [String: Any] {
        [
            "state": "ok",
            "total": 4,
            "active_sources": ["coindesk", "theblock", "jin10", "x_kol"],
            "digest": [
                "headline": "BTC 现货 ETF 连续三日净流入超 12 亿美元，风险偏好回升；美联储官员鸽派表态助推风险资产。",
                "market_tone": "bullish",
                "bullish_count": 16,
                "bearish_count": 5,
                "total_analyzed": 24,
                "generated_by": "gpt-5",
                "bullets": [
                    ["theme": "机构资金流", "summary": "美国现货 BTC ETF 单日净流入 5.4 亿美元，创近一月新高。", "sentiment": "bullish", "symbols": ["BTC/USDT"]],
                    ["theme": "宏观利率", "summary": "美元指数回落 0.4%，美债收益率下行利好非美与风险资产。", "sentiment": "bullish", "symbols": ["BTC/USDT", "ETH/USDT"]],
                    ["theme": "山寨分化", "summary": "L2 与 Meme 板块轮动加快，高 FDV 低流通代币解锁压力仍存。", "sentiment": "neutral", "symbols": ["ARB/USDT", "SOL/USDT"]],
                ],
            ],
            "timeline": [
                ["id": "news-1", "source": "The Block", "author": "Desk", "title": "Bitcoin ETFs record $540M net inflow as institutional demand accelerates", "url": "https://example.com/news-1", "published_at": isoNow(), "tickers": ["BTC/USDT"], "sentiment_score": 0.82, "sentiment_label": "bullish", "heat_score": 94.0, "market": "crypto", "ai_takeaway": "现货买盘真实承接增强，回调深度预计有限。"],
                ["id": "news-2", "source": "CoinDesk", "author": "Markets", "title": "Ethereum staking inflows hit three-month high ahead of upgrade", "url": "https://example.com/news-2", "published_at": isoNow(), "tickers": ["ETH/USDT"], "sentiment_score": 0.68, "sentiment_label": "bullish", "heat_score": 78.0, "market": "crypto", "ai_takeaway": "质押锁定流通盘，中期供给端收缩。"],
                ["id": "news-3", "source": "金十数据", "author": "宏观快讯", "title": "美联储官员：若通胀回落趋势延续，下次会议可考虑降息", "url": "https://example.com/news-3", "published_at": isoNow(), "tickers": ["BTC/USDT", "NVDA"], "sentiment_score": 0.74, "sentiment_label": "bullish", "heat_score": 88.0, "market": "macro", "ai_takeaway": "流动性预期宽松利好成长股与加密资产估值。"],
                ["id": "news-4", "source": "Tree of Alpha", "author": "Alert", "title": "Multiple low-float tokens see abnormal volume spike", "url": "https://example.com/news-4", "published_at": isoNow(), "tickers": ["TRB/USDT"], "sentiment_score": -0.35, "sentiment_label": "bearish", "heat_score": 72.0, "market": "crypto", "ai_takeaway": "警惕庄家拉高派发，避免追高。"],
            ],
        ]
    }

    private func isoNow() -> String {
        ISO8601DateFormatter().string(from: Date())
    }
}
#endif

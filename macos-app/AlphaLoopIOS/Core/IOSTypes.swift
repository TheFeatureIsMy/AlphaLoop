import Foundation

// MARK: - Three-Pillar Cockpit Navigation (Pulse / Unified Strategies & Positions / Risk Shield)

enum IOSTab: Int, Hashable, CaseIterable, Identifiable {
    case pulse = 0
    case strategies = 1
    case shield = 2

    var id: Int { rawValue }

    var title: String {
        switch self {
        case .pulse: return L10n.IOS.tabPulse
        case .strategies: return L10n.IOS.tabStrategies
        case .shield: return L10n.IOS.tabShield
        }
    }

    var systemImage: String {
        switch self {
        case .pulse: return "waveform.path.ecg"
        case .strategies: return "scope"
        case .shield: return "shield.lefthalf.filled"
        }
    }
}

// MARK: - Adaptive Appearance Mode (OLED Dark / System / Daylight Light)

enum IOSAppearanceMode: String, CaseIterable, Identifiable {
    case dark = "dark"
    case system = "system"
    case light = "light"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .dark: return L10n.zh("深色 OLED", en: "OLED Dark")
        case .system: return L10n.zh("跟随系统", en: "System")
        case .light: return L10n.zh("浅色日光", en: "Daylight")
        }
    }
}

// MARK: - Two-Channel Account Mode (Paper <-> Live ONLY)

enum IOSAccountMode: String, CaseIterable, Identifiable, Codable {
    case paper = "paper"
    case live = "live"

    var id: String { rawValue }

    var shortLabel: String {
        switch self {
        case .paper: return L10n.IOS.modePaper
        case .live: return L10n.IOS.modeLive
        }
    }

    var codeLabel: String {
        switch self {
        case .paper: return "PAPER"
        case .live: return "LIVE"
        }
    }

    var displayName: String {
        switch self {
        case .paper: return L10n.IOS.paperAccount
        case .live: return L10n.zh("实盘量化引擎", en: "Live Quant Engine")
        }
    }

    var switchSubtitle: String {
        switch self {
        case .paper:
            return L10n.zh("全市场零风险演练 · 内部统一模拟账本", en: "Risk-free rehearsal · Unified internal paper ledger")
        case .live:
            return L10n.zh("外部券商实盘通道 · Face ID 保护", en: "External broker channel · Face ID protected")
        }
    }

    var requiresBiometricForExecution: Bool { self == .live }
}

// MARK: - Price Color Convention

enum IOSPriceColorConvention: String, CaseIterable, Identifiable {
    case greenUp = "green_up"
    case redUp = "red_up"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .greenUp: return L10n.zh("绿涨红跌", en: "Green Up / Red Down")
        case .redUp: return L10n.zh("红涨绿跌", en: "Red Up / Green Down")
        }
    }
}

// MARK: - Cached Pulse Snapshot (Strictly Mode-Scoped Offline Resilience & Frame-0 Hydration)

struct IOSPulseCacheSnapshot: Codable {
    let accountMode: String
    let equity: Double
    let dailyPnl: Double
    let unrealizedPnl: Double
    let openPositionsCount: Int
    let riskState: String
    let savedAt: Date
}

// MARK: - Inspection & Follow Value Types (Deterministic IDs — Never Random UUID)

struct IOSSymbolInspection: Hashable, Identifiable {
    let symbol: String
    let stopLoss: Double?
    let takeProfit: Double?
    let entryPrice: Double?

    var id: String {
        func fmt(_ d: Double?) -> String { d.map { String(format: "%.8f", $0) } ?? "" }
        return "symbol|\(symbol)|\(fmt(entryPrice))|\(fmt(stopLoss))|\(fmt(takeProfit))"
    }

    init(symbol: String, stopLoss: Double? = nil, takeProfit: Double? = nil, entryPrice: Double? = nil) {
        self.symbol = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        self.stopLoss = stopLoss
        self.takeProfit = takeProfit
        self.entryPrice = entryPrice
    }
}

struct IOSFollowDraft: Hashable, Identifiable {
    let signalId: String?
    let symbol: String
    let side: String
    let market: String
    let sourceTag: String
    let confidencePct: Int
    let thesis: String
    let evidenceTags: [String]
    let invalidationNote: String
    let referencePrice: Double?
    let stopLoss: Double?
    let takeProfit: Double?

    var id: String {
        let px = referencePrice.map { String(format: "%.6f", $0) } ?? ""
        return "follow|\(signalId ?? "")|\(symbol)|\(side)|\(market)|\(px)"
    }

    init(
        signalId: String? = nil,
        symbol: String,
        side: String,
        market: String,
        sourceTag: String,
        confidencePct: Int,
        thesis: String,
        evidenceTags: [String],
        invalidationNote: String,
        referencePrice: Double? = nil,
        stopLoss: Double? = nil,
        takeProfit: Double? = nil
    ) {
        self.signalId = signalId
        self.symbol = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        self.side = side
        self.market = market
        self.sourceTag = sourceTag
        self.confidencePct = confidencePct
        self.thesis = thesis
        self.evidenceTags = evidenceTags
        self.invalidationNote = invalidationNote
        self.referencePrice = referencePrice
        self.stopLoss = stopLoss
        self.takeProfit = takeProfit
    }

    static func quick(
        symbol: String,
        side: String = "buy",
        thesis: String = L10n.zh("由实时行情 / 持仓发起的量化风控跟单。", en: "Quant risk-sized follow initiated from market / position."),
        referencePrice: Double? = nil,
        stopLoss: Double? = nil,
        takeProfit: Double? = nil
    ) -> IOSFollowDraft {
        let mkt = IOSMarketInference.market(for: symbol)
        return IOSFollowDraft(
            signalId: nil,
            symbol: symbol,
            side: side,
            market: mkt,
            sourceTag: L10n.zh("量化风控跟单", en: "Quant Risk Follow"),
            confidencePct: 75,
            thesis: thesis,
            evidenceTags: [
                L10n.zh("R-Multiple 风控定仓", en: "R-Multiple sizing"),
                L10n.zh("自动挂 SL/TP", en: "Attached SL/TP"),
            ],
            invalidationNote: L10n.zh("触及止损位即触发硬止损保护本金。", en: "Hard stop-loss protects principal once SL is touched."),
            referencePrice: referencePrice,
            stopLoss: stopLoss,
            takeProfit: takeProfit
        )
    }

    static func fromSignal(_ signal: IOSSignalItem) -> IOSFollowDraft {
        let side = signal.isShort ? "sell" : "buy"
        let sl = signal.stopLoss
        let invalidation: String
        if let sl, sl > 0 {
            invalidation = L10n.zh(
                "价格\(signal.isShort ? "向上突破" : "向下跌破")止损位 \(IOSThemeFreeFormat.price(sl)) 则信号逻辑失效。",
                en: "Signal invalidated if price \(signal.isShort ? "breaks above" : "drops below") SL \(IOSThemeFreeFormat.price(sl))."
            )
        } else {
            invalidation = L10n.zh("跌破风控止损位或信号归档即失效。", en: "Invalidated on SL breach or signal archive.")
        }
        return IOSFollowDraft(
            signalId: signal.id,
            symbol: signal.symbol,
            side: side,
            market: IOSMarketInference.market(for: signal.symbol),
            sourceTag: signal.sourceType ?? L10n.zh("AI 量化信号", en: "AI Quant Signal"),
            confidencePct: signal.confidencePct,
            thesis: signal.displayThesis,
            evidenceTags: Array(signal.evidence.prefix(4)).map(\.evidenceType),
            invalidationNote: invalidation,
            referencePrice: signal.entryPrice,
            stopLoss: signal.stopLoss,
            takeProfit: signal.takeProfit
        )
    }
}

// MARK: - Opportunities Segments (Typed — No Raw Int Drift)

enum IOSOpportunitiesSegment: Int, CaseIterable, Identifiable, Hashable {
    case signals = 0
    case news = 1
    case radar = 2
    case alerts = 3

    var id: Int { rawValue }

    var title: String {
        switch self {
        case .signals: return L10n.IOS.segSignals
        case .news: return L10n.IOS.segNews
        case .radar: return L10n.IOS.segRadar
        case .alerts: return L10n.IOS.segAlerts
        }
    }
}

// MARK: - Navigation Stack Routes

enum IOSRoute: Hashable {
    case symbol(IOSSymbolInspection)
    case signalDetail(String)
    case positionDetail(IOSPositionTarget)
    case strategyDetail(IOSDeploymentItem)
    case opportunities(IOSOpportunitiesSegment)
    case strategyReplay
}

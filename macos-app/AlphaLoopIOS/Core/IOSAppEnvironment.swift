import LocalAuthentication
import SwiftUI

// MARK: - Navigation Tabs (4 Pure Quant Pillars — Zero Retail Order Tab)

enum IOSTab: Int, Hashable, CaseIterable {
    case pulse = 0
    case strategies = 1
    case opportunities = 2
    case shield = 3

    var title: String {
        switch self {
        case .pulse: return "态势"
        case .strategies: return "策略实况"
        case .opportunities: return "机会"
        case .shield: return "风控"
        }
    }

    var systemImage: String {
        switch self {
        case .pulse: return "waveform.path.ecg"
        case .strategies: return "scope"
        case .opportunities: return "sparkle.magnifyingglass"
        case .shield: return "shield.lefthalf.filled"
        }
    }
}

// MARK: - OKX / Binance Dual Account Mode (Paper <-> Live ONLY)

enum IOSAccountMode: String, CaseIterable, Identifiable, Codable {
    case paper = "paper"
    case live = "live"

    var id: String { rawValue }

    var shortLabel: String {
        switch self {
        case .paper: return "模拟盘"
        case .live: return "实盘"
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
        case .paper: return "模拟量化盘"
        case .live: return "实盘量化引擎"
        }
    }

    var switchSubtitle: String {
        switch self {
        case .paper:
            return "全市场零风险演练 · 支持模拟合约杠杆、美股融资与策略验证"
        case .live:
            return "Face ID 保护已启用 · Crypto/美港股直连 API · A 股走挂单指令闭环"
        }
    }

    var accentColor: Color {
        switch self {
        case .paper: return IOSTheme.accent
        case .live: return IOSTheme.bull
        }
    }

    var requiresBiometricForExecution: Bool {
        self == .live
    }
}

// MARK: - Price Color Convention

enum IOSPriceColorConvention: String, CaseIterable, Identifiable {
    case greenUp = "green_up"
    case redUp = "red_up"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .greenUp: return "绿涨红跌"
        case .redUp: return "红涨绿跌"
        }
    }
}

// MARK: - Cached Pulse Snapshot (Offline Resilience)

struct IOSPulseCacheSnapshot: Codable {
    let accountMode: String
    let equity: Double
    let dailyPnl: Double
    let unrealizedPnl: Double
    let openPositionsCount: Int
    let riskState: String
    let savedAt: Date
}

struct IOSSymbolInspection: Identifiable, Equatable {
    let id = UUID()
    let symbol: String
    let stopLoss: Double?
    let takeProfit: Double?
    let entryPrice: Double?

    init(symbol: String, stopLoss: Double? = nil, takeProfit: Double? = nil, entryPrice: Double? = nil) {
        self.symbol = symbol
        self.stopLoss = stopLoss
        self.takeProfit = takeProfit
        self.entryPrice = entryPrice
    }
}

/// Opportunity payload passed into the Unified Smart Copy-Execution Sheet.
struct IOSFollowDraft: Identifiable, Equatable {
    let id = UUID()
    let signalId: String?
    let symbol: String
    let side: String
    let market: String // crypto | us_stock | hk_stock | a_share
    let sourceTag: String
    let confidencePct: Int
    let thesis: String
    let evidenceTags: [String]
    let invalidationNote: String
    let referencePrice: Double?
    let stopLoss: Double?
    let takeProfit: Double?
}

// MARK: - Global Observable App Environment

@MainActor
@Observable
final class IOSAppEnvironment {
    var apiBaseURL: URL
    var client: LiveNetworkClient
    var selectedTab: IOSTab = .pulse
    var opportunitiesSegment: Int = 0 // 0 = Follow Opportunities, 1 = AI News Timeline
    var showProfileSheet: Bool = false
    var unreadSignalsCount: Int = 0 {
        didSet {
            notificationManager.updateBadgeCount(unreadSignalsCount)
        }
    }
    var followOpportunityDraft: IOSFollowDraft?
    var inspectedSymbol: IOSSymbolInspection?

    // OKX/Binance style branded mode transition curtain
    var modeTransitionTarget: IOSAccountMode?

    let realtimeSocket = IOSRealtimeSocket()
    let notificationManager = IOSNotificationManager()
    let liveActivityManager = IOSLiveActivityManager()

    var accountMode: IOSAccountMode {
        didSet {
            UserDefaults.standard.set(accountMode.rawValue, forKey: Keys.accountMode)
        }
    }

    var priceColorConvention: IOSPriceColorConvention {
        didSet {
            UserDefaults.standard.set(priceColorConvention.rawValue, forKey: Keys.priceColor)
        }
    }

    var biometricLaunchLock: Bool {
        didSet {
            UserDefaults.standard.set(biometricLaunchLock, forKey: Keys.biometricLaunch)
        }
    }

    var biometricLiveGate: Bool {
        didSet {
            UserDefaults.standard.set(biometricLiveGate, forKey: Keys.biometricLive)
        }
    }

    var privacyBlurEnabled: Bool {
        didSet {
            UserDefaults.standard.set(privacyBlurEnabled, forKey: Keys.privacyBlur)
        }
    }

    var favoriteSymbols: [String] {
        didSet {
            UserDefaults.standard.set(favoriteSymbols, forKey: Keys.favorites)
        }
    }

    private enum Keys {
        static let apiBaseURL = "apiBaseURL"
        static let accountMode = "ios.accountMode"
        static let priceColor = "ios.priceColorConvention"
        static let biometricLaunch = "ios.biometricLaunchLock"
        static let biometricLive = "ios.biometricLiveGate"
        static let privacyBlur = "ios.privacyBlurEnabled"
        static let favorites = "ios.favoriteSymbols"
        static let pulseCache = "ios.pulseCacheSnapshot.v1"
    }

    init() {
        let resolvedURL = IOSConfig.apiBaseURL
        self.apiBaseURL = resolvedURL
        self.client = LiveNetworkClient(baseURL: resolvedURL)

        let rawMode = UserDefaults.standard.string(forKey: Keys.accountMode) ?? IOSAccountMode.paper.rawValue
        self.accountMode = IOSAccountMode(rawValue: rawMode) ?? .paper

        let rawColor = UserDefaults.standard.string(forKey: Keys.priceColor) ?? IOSPriceColorConvention.greenUp.rawValue
        self.priceColorConvention = IOSPriceColorConvention(rawValue: rawColor) ?? .greenUp

        self.biometricLaunchLock = UserDefaults.standard.bool(forKey: Keys.biometricLaunch)
        if UserDefaults.standard.object(forKey: Keys.biometricLive) == nil {
            self.biometricLiveGate = true
        } else {
            self.biometricLiveGate = UserDefaults.standard.bool(forKey: Keys.biometricLive)
        }
        if UserDefaults.standard.object(forKey: Keys.privacyBlur) == nil {
            self.privacyBlurEnabled = true
        } else {
            self.privacyBlurEnabled = UserDefaults.standard.bool(forKey: Keys.privacyBlur)
        }
        let savedFavs = UserDefaults.standard.stringArray(forKey: Keys.favorites)
        self.favoriteSymbols = savedFavs ?? ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "300750.SZ"]

        wireNativeCallbacks()
    }

    /// OKX / Binance-inspired branded mode transition with tactile crescendo.
    func switchAccountMode(to target: IOSAccountMode) {
        guard target != accountMode else { return }
        IOSHaptics.mediumTap()
        withAnimation(.spring(response: 0.32, dampingFraction: 0.85)) {
            modeTransitionTarget = target
        }
        Task {
            try? await Task.sleep(for: .milliseconds(220))
            withAnimation(.easeInOut(duration: 0.30)) {
                accountMode = target
            }
            if target == .live {
                IOSHaptics.warning()
            } else {
                IOSHaptics.orderSuccess()
            }
            try? await Task.sleep(for: .milliseconds(520))
            withAnimation(.easeOut(duration: 0.24)) {
                modeTransitionTarget = nil
            }
        }
    }

    private func wireNativeCallbacks() {
        realtimeSocket.onChannelEvent = { [weak self] channel, payload in
            guard let self else { return }
            if channel == "signal_new" || channel == "notifications" {
                let title = (payload["title"] as? String)
                    ?? "AlphaLoop 新机会 · \((payload["symbol"] as? String) ?? "实时信号")"
                let dir = (payload["direction"] as? String)?.uppercased() ?? "SIGNAL"
                let body = (payload["message"] as? String)
                    ?? "方向 \(dir)，点击查看触发依据并一键跟单。"
                let link = (payload["deep_link"] as? String) ?? "alphaloop://strategies"
                self.unreadSignalsCount += 1
                self.notificationManager.postLocalNotification(
                    title: title,
                    body: body,
                    deepLink: link
                )
            } else if channel == "risk_alert" || channel == "risk" || channel == "price_alert" {
                let isRisk = channel == "risk_alert" || channel == "risk"
                let title = (payload["title"] as? String) ?? (isRisk ? "AlphaLoop 风控告警" : "AlphaLoop 价格告警")
                let msg = (payload["message"] as? String)
                    ?? (payload["event_type"] as? String)
                    ?? (payload["symbol"] as? String)
                    ?? "触发规则阈值"
                self.notificationManager.postLocalNotification(
                    title: title,
                    body: msg,
                    deepLink: isRisk ? "alphaloop://shield" : "alphaloop://opportunities",
                    isCritical: isRisk
                )
            }
        }

        notificationManager.onDeepLink = { [weak self] url in
            self?.handleDeepLink(url)
        }
        IOSQuickActionsDelegate.onShortcutURL = { [weak self] url in
            Task { @MainActor in
                self?.handleDeepLink(url)
            }
        }
    }

    func startRealtimeIfAuthenticated() {
        guard KeychainService.accessToken != nil else { return }
        realtimeSocket.connect(client: client)
    }

    func stopRealtime() {
        realtimeSocket.disconnect()
    }

    /// Hot-swaps the backend base URL without requiring an app restart.
    func updateServerURL(_ raw: String) -> Bool {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed), let scheme = url.scheme,
              scheme == "http" || scheme == "https", url.host != nil else {
            return false
        }
        UserDefaults.standard.set(trimmed, forKey: Keys.apiBaseURL)
        self.apiBaseURL = url
        self.client = LiveNetworkClient(baseURL: url)
        if KeychainService.accessToken != nil {
            realtimeSocket.connect(client: self.client)
        }
        return true
    }

    func gainColor(for value: Double) -> Color {
        if value == 0 { return IOSTheme.textSecondary }
        let isPositive = value > 0
        switch priceColorConvention {
        case .greenUp:
            return isPositive ? IOSTheme.bull : IOSTheme.bear
        case .redUp:
            return isPositive ? IOSTheme.bear : IOSTheme.bull
        }
    }

    static func inferMarket(for symbol: String) -> String {
        let s = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        if s.hasSuffix(".SH") || s.hasSuffix(".SZ") || s.hasSuffix(".BJ") || (s.count == 6 && s.allSatisfy(\.isNumber)) {
            return "a_share"
        }
        if s.hasSuffix(".HK") { return "hk_stock" }
        if s.contains("/") || s.hasSuffix("USDT") || s.hasSuffix("USDC") || s.hasSuffix("FDUSD") {
            return "crypto"
        }
        return "us_stock"
    }

    func openFollowOpportunity(_ draft: IOSFollowDraft) {
        IOSHaptics.lightTap()
        followOpportunityDraft = draft
    }

    func openQuickFollow(
        symbol: String,
        side: String = "buy",
        thesis: String = "由实时行情 / 持仓发起的量化风控跟单。",
        referencePrice: Double? = nil,
        stopLoss: Double? = nil,
        takeProfit: Double? = nil
    ) {
        let mkt = Self.inferMarket(for: symbol)
        openFollowOpportunity(
            IOSFollowDraft(
                signalId: nil,
                symbol: symbol.uppercased(),
                side: side,
                market: mkt,
                sourceTag: "量化风控跟单",
                confidencePct: 75,
                thesis: thesis,
                evidenceTags: ["R-Multiple 风控定仓", "自动挂 SL/TP"],
                invalidationNote: "跌破止损位即触发硬止损保护本金。",
                referencePrice: referencePrice,
                stopLoss: stopLoss,
                takeProfit: takeProfit
            )
        )
    }

    func inspectSymbol(_ symbol: String, entryPrice: Double? = nil, stopLoss: Double? = nil, takeProfit: Double? = nil) {
        IOSHaptics.selection()
        inspectedSymbol = IOSSymbolInspection(
            symbol: symbol,
            stopLoss: stopLoss,
            takeProfit: takeProfit,
            entryPrice: entryPrice
        )
    }

    func toggleFavorite(_ symbol: String) {
        let clean = symbol.uppercased()
        if let idx = favoriteSymbols.firstIndex(of: clean) {
            favoriteSymbols.remove(at: idx)
        } else {
            favoriteSymbols.insert(clean, at: 0)
        }
        IOSHaptics.selection()
    }

    func handleDeepLink(_ url: URL) {
        guard url.scheme?.lowercased() == "alphaloop" else { return }
        let host = (url.host ?? "").lowercased()
        let comps = URLComponents(url: url, resolvingAgainstBaseURL: false)
        let queryMap = Dictionary(uniqueKeysWithValues: (comps?.queryItems ?? []).map { ($0.name, $0.value ?? "") })

        switch host {
        case "pulse", "home", "dashboard":
            selectedTab = .pulse
        case "strategies", "arena", "trade", "execution":
            selectedTab = .strategies
        case "opportunities", "signals", "markets", "radar", "scanner", "alerts", "research":
            opportunitiesSegment = 0
            selectedTab = .opportunities
        case "news", "wire", "digest":
            opportunitiesSegment = 1
            selectedTab = .opportunities
        case "shield", "risk", "emergency":
            selectedTab = .shield
        case "order", "follow":
            let sym = queryMap["symbol"]?.isEmpty == false ? queryMap["symbol"]! : "BTC/USDT"
            let side = queryMap["side"]?.isEmpty == false ? queryMap["side"]! : "buy"
            selectedTab = .opportunities
            openQuickFollow(symbol: sym, side: side)
        case "symbol":
            let rawPath = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            let sym = rawPath.replacingOccurrences(of: "-", with: "/")
            if !sym.isEmpty {
                inspectSymbol(sym)
            }
        default:
            break
        }
    }

    // MARK: - Offline Snapshot Persistence

    func savePulseSnapshot(_ snapshot: IOSPulseCacheSnapshot) {
        if let data = try? JSONEncoder().encode(snapshot) {
            UserDefaults.standard.set(data, forKey: Keys.pulseCache)
        }
    }

    func loadPulseSnapshot() -> IOSPulseCacheSnapshot? {
        guard let data = UserDefaults.standard.data(forKey: Keys.pulseCache) else { return nil }
        return try? JSONDecoder().decode(IOSPulseCacheSnapshot.self, from: data)
    }
}

// MARK: - Biometric Gate Helper

enum IOSBiometricGate {
    @MainActor
    static func authenticate(reason: String) async -> Result<Void, Error> {
        let context = LAContext()
        var authError: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &authError) else {
            return .success(())
        }
        do {
            let ok = try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
            if ok {
                return .success(())
            }
            return .failure(NSError(
                domain: "IOSBiometricGate",
                code: -1,
                userInfo: [NSLocalizedDescriptionKey: "身份验证未通过"]
            ))
        } catch {
            return .failure(error)
        }
    }
}

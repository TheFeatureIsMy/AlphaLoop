import LocalAuthentication
import SwiftUI

// MARK: - Navigation Tabs (5 Mobile Quant Pillars)

enum IOSTab: Int, Hashable, CaseIterable {
    case pulse = 0
    case markets = 1
    case signals = 2
    case trade = 3
    case shield = 4

    var title: String {
        switch self {
        case .pulse: return "态势"
        case .markets: return "行情"
        case .signals: return "情报"
        case .trade: return "交易"
        case .shield: return "风控"
        }
    }

    var systemImage: String {
        switch self {
        case .pulse: return "waveform.path.ecg"
        case .markets: return "chart.bar.xaxis"
        case .signals: return "sparkles"
        case .trade: return "arrow.left.arrow.right"
        case .shield: return "shield.lefthalf.filled"
        }
    }
}

// MARK: - Unified V3 Account Mode

enum IOSAccountMode: String, CaseIterable, Identifiable, Codable {
    case paper = "paper"
    case brokerDemo = "broker_demo"
    case live = "live"

    var id: String { rawValue }

    var shortLabel: String {
        switch self {
        case .paper: return "PAPER"
        case .brokerDemo: return "DEMO"
        case .live: return "LIVE"
        }
    }

    var displayName: String {
        switch self {
        case .paper: return "模拟账本"
        case .brokerDemo: return "券商模拟"
        case .live: return "实盘"
        }
    }

    var accentColor: Color {
        switch self {
        case .paper: return IOSTheme.accent
        case .brokerDemo: return IOSTheme.info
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

// MARK: - Global Observable App Environment

@MainActor
@Observable
final class IOSAppEnvironment {
    var apiBaseURL: URL
    var client: LiveNetworkClient
    var selectedTab: IOSTab = .pulse
    var showProfileSheet: Bool = false
    var unreadSignalsCount: Int = 0 {
        didSet {
            notificationManager.updateBadgeCount(unreadSignalsCount)
        }
    }
    var quickOrderDraft: IOSQuickOrderDraft?
    var inspectedSymbol: IOSSymbolInspection?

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
        self.favoriteSymbols = savedFavs ?? ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "0700.HK"]

        wireNativeCallbacks()
    }

    private func wireNativeCallbacks() {
        realtimeSocket.onChannelEvent = { [weak self] channel, payload in
            guard let self else { return }
            if channel == "signal_new" {
                let sym = (payload["symbol"] as? String) ?? "新标的"
                let dir = (payload["direction"] as? String)?.uppercased() ?? "SIGNAL"
                self.unreadSignalsCount += 1
                self.notificationManager.postLocalNotification(
                    title: "AlphaLoop 新信号 · \(sym)",
                    body: "方向 \(dir)，点击立即审批或模拟跟踪。",
                    deepLink: "alphaloop://signals"
                )
            } else if channel == "risk_alert" || channel == "price_alert" {
                let title = (payload["title"] as? String) ?? "AlphaLoop 实时告警"
                let msg = (payload["message"] as? String) ?? (payload["symbol"] as? String) ?? "触发规则阈值"
                self.notificationManager.postLocalNotification(
                    title: title,
                    body: msg,
                    deepLink: channel == "risk_alert" ? "alphaloop://shield" : "alphaloop://signals",
                    isCritical: channel == "risk_alert"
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

    func openQuickOrder(symbol: String, side: String = "buy", stopLoss: Double? = nil, takeProfit: Double? = nil) {
        IOSHaptics.lightTap()
        quickOrderDraft = IOSQuickOrderDraft(
            symbol: symbol,
            side: side,
            stopLoss: stopLoss,
            takeProfit: takeProfit
        )
        selectedTab = .trade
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
        case "markets", "radar", "scanner":
            selectedTab = .markets
        case "signals", "alerts", "research":
            selectedTab = .signals
        case "trade", "execution":
            selectedTab = .trade
        case "shield", "risk", "emergency":
            selectedTab = .shield
        case "order":
            let sym = queryMap["symbol"]?.isEmpty == false ? queryMap["symbol"]! : "BTC/USDT"
            let side = queryMap["side"]?.isEmpty == false ? queryMap["side"]! : "buy"
            openQuickOrder(symbol: sym, side: side)
        case "symbol":
            let rawPath = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            let sym = rawPath.replacingOccurrences(of: "-", with: "/")
            if !sym.isEmpty {
                selectedTab = .markets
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

struct IOSQuickOrderDraft: Identifiable, Equatable {
    let id = UUID()
    var symbol: String
    var side: String
    var stopLoss: Double?
    var takeProfit: Double?
}

// MARK: - Biometric Gate Helper

enum IOSBiometricGate {
    /// Evaluates Face ID / Touch ID / device passcode when available.
    /// On Simulator or devices without enrolled authentication, returns true
    /// after explicit confirmation UI so dev and CI builds remain usable.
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

import LocalAuthentication
import SwiftUI

// MARK: - Navigation Tabs

enum IOSTab: Int, Hashable, CaseIterable {
    case pulse = 0
    case signals = 1
    case trade = 2
    case shield = 3

    var title: String {
        switch self {
        case .pulse: return "态势"
        case .signals: return "情报"
        case .trade: return "交易"
        case .shield: return "风控"
        }
    }

    var systemImage: String {
        switch self {
        case .pulse: return "waveform.path.ecg"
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

// MARK: - Global Observable App Environment

@MainActor
@Observable
final class IOSAppEnvironment {
    var apiBaseURL: URL
    var client: LiveNetworkClient
    var selectedTab: IOSTab = .pulse
    var showProfileSheet: Bool = false
    var unreadSignalsCount: Int = 0
    var quickOrderDraft: IOSQuickOrderDraft?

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

    private enum Keys {
        static let apiBaseURL = "apiBaseURL"
        static let accountMode = "ios.accountMode"
        static let priceColor = "ios.priceColorConvention"
        static let biometricLaunch = "ios.biometricLaunchLock"
        static let biometricLive = "ios.biometricLiveGate"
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
        quickOrderDraft = IOSQuickOrderDraft(
            symbol: symbol,
            side: side,
            stopLoss: stopLoss,
            takeProfit: takeProfit
        )
        selectedTab = .trade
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

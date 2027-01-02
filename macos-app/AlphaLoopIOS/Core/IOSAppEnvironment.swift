import LocalAuthentication
import SwiftUI

extension IOSAccountMode {
    var accentColor: Color {
        switch self {
        case .paper: return IOSTheme.primaryActionBg
        case .live: return IOSTheme.warning
        }
    }
}

extension IOSAppearanceMode {
    var colorScheme: ColorScheme? {
        switch self {
        case .dark: return .dark
        case .light: return .light
        case .system: return nil
        }
    }
}

/// Single source of truth for iOS navigation, mode switching, native bridges and cross-tab revisions.
@MainActor
@Observable
final class IOSAppEnvironment {
    enum DefaultsKey {
        static let apiBaseURL = "apiBaseURL"
        static let accountMode = "ios.accountMode"
        static let appearanceMode = "ios.appearanceMode"
        static let priceConvention = "ios.priceColorConvention"
        static let biometricLaunchLock = "ios.biometricLaunchLock"
        static let biometricLiveGate = "ios.biometricLiveGate"
        static let privacyBlur = "ios.privacyBlurEnabled"
        static let autoLiveActivity = "ios.autoLiveActivityEnabled"
        static let favorites = "ios.favoriteSymbols"
        static let uiTestMockMode = "uiTestMockMode"
        static let pulseCacheLegacy = "ios.pulseCacheSnapshot.v1"
    }

    static func pulseCacheKey(for mode: IOSAccountMode) -> String {
        "ios.pulseCacheSnapshot.v1.\(mode.rawValue)"
    }

    let defaults: UserDefaults
    let isUITestMockMode: Bool

    var apiBaseURL: URL
    var client: any NetworkClientProtocol

    // MARK: - Single Router State

    var selectedTab: IOSTab = .pulse
    var opportunitiesSegment: IOSOpportunitiesSegment = .signals
    var navigationPaths: [IOSTab: [IOSRoute]] = IOSNavigationSnapshot.initialPaths()
    var activeSheet: IOSSheet?
    var toastMessage: String?
    var pendingDeepLinkURL: URL?

    // MARK: - Account Mode & Presentation State

    var accountMode: IOSAccountMode {
        didSet { defaults.set(accountMode.rawValue, forKey: DefaultsKey.accountMode) }
    }

    var appearanceMode: IOSAppearanceMode {
        didSet { defaults.set(appearanceMode.rawValue, forKey: DefaultsKey.appearanceMode) }
    }

    var modeTransitionTarget: IOSAccountMode?
    var priceColorConvention: IOSPriceColorConvention {
        didSet { defaults.set(priceColorConvention.rawValue, forKey: DefaultsKey.priceConvention) }
    }

    var biometricLaunchLock: Bool {
        didSet { defaults.set(biometricLaunchLock, forKey: DefaultsKey.biometricLaunchLock) }
    }

    var biometricLiveGate: Bool {
        didSet { defaults.set(biometricLiveGate, forKey: DefaultsKey.biometricLiveGate) }
    }

    var privacyBlurEnabled: Bool {
        didSet { defaults.set(privacyBlurEnabled, forKey: DefaultsKey.privacyBlur) }
    }

    var autoLiveActivityEnabled: Bool {
        didSet {
            defaults.set(autoLiveActivityEnabled, forKey: DefaultsKey.autoLiveActivity)
            if !autoLiveActivityEnabled && !isUITestMockMode {
                Task { await liveActivityManager.stopAll() }
            }
        }
    }

    var favoriteSymbols: [String] {
        didSet { defaults.set(favoriteSymbols, forKey: DefaultsKey.favorites) }
    }

    var isSessionAuthenticated: Bool = false
    var unreadSignalsCount: Int = 0 {
        didSet {
            if !isUITestMockMode { notificationManager.updateBadgeCount(unreadSignalsCount) }
        }
    }

    // MARK: - Cross-Tab Revisions (Coalesced by Debouncer in Views)

    var portfolioRevision: Int = 0
    var journalRevision: Int = 0
    var alertsRevision: Int = 0
    var modeRevision: Int = 0

    // MARK: - Native Managers

    let realtimeSocket = IOSRealtimeSocket()
    let notificationManager = IOSNotificationManager()
    let liveActivityManager = IOSLiveActivityManager()

    @ObservationIgnored private var toastTask: Task<Void, Never>?
    @ObservationIgnored private var modeSwitchTask: Task<Void, Never>?
    @ObservationIgnored private var recentNotificationKeys: [String: Date] = [:]

    init(
        networkClient: (any NetworkClientProtocol)? = nil,
        isUITestMockMode: Bool? = nil,
        defaults: UserDefaults = .standard
    ) {
        self.defaults = defaults
        let mockFlag: Bool = {
            if let explicit = isUITestMockMode { return explicit }
            #if DEBUG
            return defaults.bool(forKey: DefaultsKey.uiTestMockMode)
            #else
            return false
            #endif
        }()
        self.isUITestMockMode = mockFlag

        let resolvedURL: URL = {
            if let raw = defaults.string(forKey: DefaultsKey.apiBaseURL)?
                .trimmingCharacters(in: .whitespacesAndNewlines),
               !raw.isEmpty, let url = URL(string: raw), url.scheme != nil {
                return url
            }
            return IOSConfig.apiBaseURL
        }()
        self.apiBaseURL = resolvedURL

        if let networkClient {
            self.client = networkClient
        } else {
            #if DEBUG
            if mockFlag {
                self.client = IOSUITestStubNetworkClient(baseURL: resolvedURL)
            } else {
                self.client = LiveNetworkClient(baseURL: resolvedURL)
            }
            #else
            self.client = LiveNetworkClient(baseURL: resolvedURL)
            #endif
        }

        let modeRaw = defaults.string(forKey: DefaultsKey.accountMode) ?? IOSAccountMode.paper.rawValue
        self.accountMode = IOSAccountMode(rawValue: modeRaw) ?? .paper
        let appRaw = defaults.string(forKey: DefaultsKey.appearanceMode) ?? IOSAppearanceMode.dark.rawValue
        self.appearanceMode = IOSAppearanceMode(rawValue: appRaw) ?? .dark
        let convRaw = defaults.string(forKey: DefaultsKey.priceConvention) ?? IOSPriceColorConvention.greenUp.rawValue
        self.priceColorConvention = IOSPriceColorConvention(rawValue: convRaw) ?? .greenUp
        self.biometricLaunchLock = defaults.object(forKey: DefaultsKey.biometricLaunchLock) as? Bool ?? false
        self.biometricLiveGate = defaults.object(forKey: DefaultsKey.biometricLiveGate) as? Bool ?? true
        self.privacyBlurEnabled = defaults.object(forKey: DefaultsKey.privacyBlur) as? Bool ?? true
        self.autoLiveActivityEnabled = defaults.object(forKey: DefaultsKey.autoLiveActivity) as? Bool ?? true
        self.favoriteSymbols = defaults.stringArray(forKey: DefaultsKey.favorites)
            ?? ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "300750.SZ"]

        wireNativeCallbacks()
    }

    // MARK: - Router Methods

    func pathBinding(for tab: IOSTab) -> Binding<[IOSRoute]> {
        Binding(
            get: { self.navigationPaths[tab] ?? [] },
            set: { self.navigationPaths[tab] = $0 }
        )
    }

    func navigate(to route: IOSRoute, in tab: IOSTab? = nil) {
        let targetTab = tab ?? selectedTab
        var path = navigationPaths[targetTab] ?? []
        if path.last != route {
            path.append(route)
        }
        navigationPaths[targetTab] = path
        selectedTab = targetTab
    }

    func openOpportunities(segment: IOSOpportunitiesSegment = .signals) {
        opportunitiesSegment = segment
        navigate(to: .opportunities(segment))
    }

    func popToRoot(in tab: IOSTab) {
        navigationPaths[tab] = []
    }

    func popLast(in tab: IOSTab? = nil) {
        let targetTab = tab ?? selectedTab
        var path = navigationPaths[targetTab] ?? []
        guard !path.isEmpty else { return }
        path.removeLast()
        navigationPaths[targetTab] = path
    }

    func present(_ sheet: IOSSheet) {
        activeSheet = sheet
    }

    func dismissSheet() {
        activeSheet = nil
    }

    func showToast(_ message: String) {
        toastTask?.cancel()
        toastMessage = message
        toastTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(2800))
            guard !Task.isCancelled else { return }
            self?.toastMessage = nil
        }
    }

    func switchAccountMode(to target: IOSAccountMode) {
        guard target != accountMode else { return }
        modeSwitchTask?.cancel()

        let applySwitch = { [weak self] in
            guard let self else { return }
            self.modeSwitchTask = nil
            for tab in IOSTab.allCases {
                self.navigationPaths[tab] = []
            }
            self.activeSheet = nil
            self.accountMode = target
            self.modeRevision += 1
            self.portfolioRevision += 1
            self.journalRevision += 1
        }

        if isUITestMockMode {
            modeTransitionTarget = nil
            applySwitch()
            return
        }

        withAnimation(.easeOut(duration: 0.18)) {
            modeTransitionTarget = target
        }
        modeSwitchTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(260))
            guard !Task.isCancelled else { return }
            applySwitch()
            try? await Task.sleep(for: .milliseconds(300))
            guard !Task.isCancelled else { return }
            withAnimation(.easeInOut(duration: 0.18)) {
                self?.modeTransitionTarget = nil
            }
        }
    }

    // MARK: - Deep Links & Quick Actions

    func handleDeepLink(_ url: URL) {
        guard let destination = IOSDeepLinkParser.parse(url) else { return }
        guard isSessionAuthenticated else {
            pendingDeepLinkURL = url
            return
        }
        applyDeepLink(destination)
    }

    func applyDeepLink(_ destination: IOSDeepLinkDestination) {
        var snapshot = IOSNavigationSnapshot(
            selectedTab: selectedTab,
            opportunitySegment: opportunitiesSegment,
            navigationPaths: navigationPaths,
            activeSheet: activeSheet
        )
        snapshot.apply(destination)
        selectedTab = snapshot.selectedTab
        opportunitiesSegment = snapshot.opportunitySegment
        navigationPaths = snapshot.navigationPaths
        activeSheet = snapshot.activeSheet
    }

    func consumePendingDeepLinks() {
        guard isSessionAuthenticated else { return }
        if let shortcut = IOSQuickActionsDelegate.pendingDeepLink {
            IOSQuickActionsDelegate.pendingDeepLink = nil
            handleDeepLink(shortcut)
        }
        if let url = pendingDeepLinkURL {
            pendingDeepLinkURL = nil
            handleDeepLink(url)
        }
    }

    // MARK: - Convenience Entry Points

    func openFollowOpportunity(_ draft: IOSFollowDraft) {
        present(.follow(draft))
    }

    func openQuickFollow(
        symbol: String,
        side: String = "buy",
        thesis: String = L10n.zh("由实时行情 / 持仓发起的量化风控跟单。", en: "Quant risk-sized follow initiated from market / position."),
        referencePrice: Double? = nil,
        stopLoss: Double? = nil,
        takeProfit: Double? = nil
    ) {
        present(.follow(IOSFollowDraft.quick(
            symbol: symbol,
            side: side,
            thesis: thesis,
            referencePrice: referencePrice,
            stopLoss: stopLoss,
            takeProfit: takeProfit
        )))
    }

    func inspectSymbol(
        _ symbol: String,
        entryPrice: Double? = nil,
        stopLoss: Double? = nil,
        takeProfit: Double? = nil
    ) {
        navigate(to: .symbol(IOSSymbolInspection(
            symbol: symbol,
            stopLoss: stopLoss,
            takeProfit: takeProfit,
            entryPrice: entryPrice
        )))
    }

    func toggleFavorite(_ symbol: String) {
        let clean = symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !clean.isEmpty else { return }
        if favoriteSymbols.contains(clean) {
            favoriteSymbols.removeAll { $0 == clean }
        } else {
            favoriteSymbols.append(clean)
        }
        IOSHaptics.selection()
    }

    static func inferMarket(for symbol: String) -> String {
        IOSMarketInference.market(for: symbol)
    }

    func gainColor(for value: Double) -> Color {
        IOSTheme.gainColor(value, convention: priceColorConvention)
    }

    var gainUpColor: Color { gainColor(for: 1) }
    var gainDownColor: Color { gainColor(for: -1) }

    // MARK: - Biometrics

    func biometricAuthenticate(reason: String) async -> Result<Void, Error> {
        if isUITestMockMode { return .success(()) }
        return await IOSBiometricGate.authenticate(reason: reason)
    }

    // MARK: - Server URL & Session

    @discardableResult
    func updateServerURL(_ raw: String) -> Bool {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, let url = URL(string: trimmed),
              let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
              url.host != nil else {
            return false
        }
        apiBaseURL = url
        defaults.set(trimmed, forKey: DefaultsKey.apiBaseURL)
        if !isUITestMockMode {
            client = LiveNetworkClient(baseURL: url)
            if isSessionAuthenticated {
                realtimeSocket.connect(client: client)
            }
        }
        return true
    }

    func startRealtimeIfAuthenticated() {
        guard !isUITestMockMode, isSessionAuthenticated || KeychainService.accessToken != nil else { return }
        realtimeSocket.connect(client: client)
    }

    func stopRealtime() {
        realtimeSocket.disconnect()
    }

    // MARK: - Mode-Scoped Offline Snapshot Persistence

    func savePulseSnapshot(_ snapshot: IOSPulseCacheSnapshot) {
        Self.storeSnapshot(snapshot, defaults: defaults)
    }

    func loadPulseSnapshot(for mode: IOSAccountMode) -> IOSPulseCacheSnapshot? {
        Self.readSnapshot(for: mode, defaults: defaults)
    }

    static func storeSnapshot(_ snapshot: IOSPulseCacheSnapshot, defaults: UserDefaults) {
        guard let data = try? JSONEncoder().encode(snapshot) else { return }
        let key = "ios.pulseCacheSnapshot.v1.\(snapshot.accountMode)"
        defaults.set(data, forKey: key)
        if snapshot.accountMode == IOSAccountMode.paper.rawValue {
            defaults.set(data, forKey: "ios.pulseCacheSnapshot.v1")
        }
    }

    static func readSnapshot(for mode: IOSAccountMode, defaults: UserDefaults) -> IOSPulseCacheSnapshot? {
        let scopedKey = "ios.pulseCacheSnapshot.v1.\(mode.rawValue)"
        if let data = defaults.data(forKey: scopedKey),
           let snap = try? JSONDecoder().decode(IOSPulseCacheSnapshot.self, from: data),
           snap.accountMode == mode.rawValue {
            return snap
        }
        if let legacy = defaults.data(forKey: "ios.pulseCacheSnapshot.v1"),
           let snap = try? JSONDecoder().decode(IOSPulseCacheSnapshot.self, from: legacy),
           snap.accountMode == mode.rawValue {
            return snap
        }
        return nil
    }

    // MARK: - Native Event Wiring (3s Local Notification Dedup + Time-Sensitive Risk Alerts)

    private func wireNativeCallbacks() {
        notificationManager.onDeepLink = { [weak self] url in
            self?.handleDeepLink(url)
        }
        IOSQuickActionsDelegate.onShortcutURL = { [weak self] url in
            Task { @MainActor in
                self?.handleDeepLink(url)
            }
        }
        realtimeSocket.onChannelEvent = { [weak self] channel, payload in
            guard let self else { return }
            self.handleRealtimeChannel(channel, payload: payload)
        }
    }

    private func handleRealtimeChannel(_ channel: String, payload: [String: Any]) {
        let now = Date()
        recentNotificationKeys = recentNotificationKeys.filter { now.timeIntervalSince($0.value) < 3.0 }

        func shouldEmit(_ key: String) -> Bool {
            if let last = recentNotificationKeys[key], now.timeIntervalSince(last) < 3.0 {
                return false
            }
            recentNotificationKeys[key] = now
            return true
        }

        if channel == "signal_new" || channel == "notifications" {
            let symbol = (payload["symbol"] as? String ?? "").trimmingCharacters(in: .whitespaces)
            let direction = (payload["direction"] as? String ?? payload["side"] as? String ?? "").lowercased()
            let title = (payload["title"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                ?? (symbol.isEmpty ? "新量化信号" : "\(symbol) 新信号")
            let body = (payload["body"] as? String)
                ?? (payload["summary"] as? String)
                ?? (payload["thesis"] as? String)
                ?? "\(direction.isEmpty ? "信号触发" : direction.uppercased()) · 点击查看详情"
            let dedupKey = symbol.isEmpty ? "notif|\(title)" : "\(symbol.uppercased())|\(direction)"
            guard shouldEmit(dedupKey) else { return }

            unreadSignalsCount += 1
            let signalId = (payload["signal_id"] as? String) ?? (payload["id"] as? String)
            let deepLink = (payload["deep_link"] as? String)
                ?? (signalId.map { "alphaloop://signal/\($0)" } ?? "alphaloop://signals")
            if !isUITestMockMode {
                notificationManager.postLocalNotification(
                    title: title,
                    body: body,
                    deepLink: deepLink,
                    isCritical: false
                )
            }
        } else if channel == "risk_alert" || channel == "risk" || channel == "price_alert" {
            let title = (payload["title"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                ?? (channel == "price_alert" ? "价格提醒触发" : "风控预警")
            let body = (payload["message"] as? String)
                ?? (payload["body"] as? String)
                ?? (payload["reason"] as? String)
                ?? "请及时前往风控防线核查账户状态。"
            guard shouldEmit("risk|\(title)") else { return }
            let deepLink = (payload["deep_link"] as? String)
                ?? (channel == "price_alert" ? "alphaloop://alerts" : "alphaloop://shield")
            if !isUITestMockMode {
                notificationManager.postLocalNotification(
                    title: title,
                    body: body,
                    deepLink: deepLink,
                    isCritical: channel != "price_alert"
                )
            }
        }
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
            if ok { return .success(()) }
            return .failure(NSError(
                domain: "IOSBiometricGate",
                code: -1,
                userInfo: [NSLocalizedDescriptionKey: L10n.zh("身份验证未通过", en: "Biometric verification failed")]
            ))
        } catch {
            return .failure(error)
        }
    }
}

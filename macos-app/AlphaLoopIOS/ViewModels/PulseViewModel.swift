import Foundation

@MainActor
@Observable
final class PulseViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var paperAccount: IOSPaperAccountSummary?
    var brokerOverview: IOSBrokerOverviewResponse?
    var paperPositions: [IOSPaperPositionItem] = []
    var journalOverview: IOSJournalOverviewResponse?
    var riskOverview: RiskOverviewBFFResponse?

    var sectionErrors: [String: String] = [:]
    var loadError: String?
    var actionError: String?
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false
    var usingCachedData: Bool = false
    var cachedSnapshot: IOSPulseCacheSnapshot?
    var actionInFlight: Bool = false
    var lastUpdatedAt: Date?

    @ObservationIgnored var loadCachedSnapshot: ((IOSAccountMode) -> IOSPulseCacheSnapshot?)?
    @ObservationIgnored var saveCachedSnapshot: ((IOSPulseCacheSnapshot) -> Void)?
    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0
    @ObservationIgnored private let portfolioDebouncer = IOSDebouncer()
    @ObservationIgnored private let riskDebouncer = IOSDebouncer()

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        self.client = client
        self.accountMode = accountMode
    }

    func configure(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        let modeChanged = self.accountMode != accountMode
        let baseChanged = self.client.baseURL != client.baseURL
        self.client = client
        self.accountMode = accountMode
        if modeChanged || baseChanged {
            cancelInFlight()
            sectionErrors = [:]
            loadError = nil
            actionError = nil
            usingCachedData = false
            cachedSnapshot = nil
            if modeChanged {
                paperAccount = nil
                brokerOverview = nil
                paperPositions = []
                journalOverview = nil
                riskOverview = nil
            }
        }
    }

    var isInitialLoading: Bool {
        isLoading
            && paperAccount == nil
            && brokerOverview == nil
            && openTargets.isEmpty
            && pendingTargets.isEmpty
            && cachedSnapshot == nil
            && !hasLoadedOnce
    }

    var hasAnyAccountData: Bool {
        paperAccount != nil || brokerOverview != nil || usingCachedData
    }

    var openTargets: [IOSPositionTarget] {
        switch accountMode {
        case .paper:
            return paperPositions.compactMap(IOSPositionTarget.from).filter { $0.kind == .paperOpen }
        case .live:
            return (brokerOverview?.positions ?? []).map(IOSPositionTarget.from)
        }
    }

    var pendingTargets: [IOSPositionTarget] {
        switch accountMode {
        case .paper:
            return paperPositions.compactMap(IOSPositionTarget.from).filter { $0.kind == .paperPending }
        case .live:
            return (brokerOverview?.orders ?? [])
                .filter { IOSPositionTarget.isOpenBrokerOrder($0.status) }
                .map(IOSPositionTarget.from)
        }
    }

    var equity: Double {
        if usingCachedData, let cachedSnapshot { return cachedSnapshot.equity }
        switch accountMode {
        case .paper:
            return paperAccount?.equity ?? 0
        case .live:
            return (brokerOverview?.accounts ?? []).reduce(0) { $0 + $1.equity }
        }
    }

    var cash: Double {
        switch accountMode {
        case .paper: return paperAccount?.cash ?? 0
        case .live: return (brokerOverview?.accounts ?? []).reduce(0) { $0 + $1.cash }
        }
    }

    var dailyPnl: Double {
        if usingCachedData, let cachedSnapshot { return cachedSnapshot.dailyPnl }
        if let summary = journalOverview?.summary { return summary.dailyPnlUsd }
        return paperAccount?.totalPnl ?? 0
    }

    var unrealizedPnl: Double {
        if usingCachedData, let cachedSnapshot { return cachedSnapshot.unrealizedPnl }
        switch accountMode {
        case .paper:
            return paperAccount?.unrealizedPnl ?? openTargets.reduce(0) { $0 + ($1.unrealizedPnl ?? 0) }
        case .live:
            return (brokerOverview?.positions ?? []).reduce(0) { $0 + $1.unrealizedPnl }
        }
    }

    var equityPoints: [IOSJournalEquityPoint] {
        journalOverview?.equityCurve ?? []
    }

    var brokerAccounts: [IOSBrokerAccountItem] {
        brokerOverview?.accounts ?? []
    }

    var brokerErrors: [String] {
        brokerOverview?.errors ?? []
    }

    var isManualBlocked: Bool {
        riskOverview?.activeLocks.contains { $0.lock == "manual_block" } ?? false
    }

    var isEmergencyLocked: Bool {
        riskOverview?.emergencyLocked ?? false
    }

    var riskState: String {
        if usingCachedData, let cachedSnapshot { return cachedSnapshot.riskState }
        return riskOverview?.state ?? "normal"
    }

    func cancelInFlight() {
        refreshTask?.cancel()
        refreshTask = nil
        portfolioDebouncer.cancel()
        riskDebouncer.cancel()
        refreshGeneration &+= 1
        isLoading = false
    }

    func runLifecycle(client: any NetworkClientProtocol, accountMode: IOSAccountMode) async {
        configure(client: client, accountMode: accountMode)
        await refresh(force: true)
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(20))
            guard !Task.isCancelled else { break }
            await refresh(force: false)
        }
    }

    func schedulePortfolioRefresh() {
        portfolioDebouncer.schedule(after: 900) { [weak self] in
            await self?.refresh(force: false)
        }
    }

    func scheduleRiskRefresh() {
        riskDebouncer.schedule(after: 900) { [weak self] in
            await self?.refreshRiskDomain()
        }
    }

    func refreshRiskDomain() async {
        let risk = try? await APIRiskBFF(client: client).getOverview()
        if let risk {
            riskOverview = risk
            sectionErrors["risk"] = nil
        } else {
            sectionErrors["risk"] = L10n.zh("风控状态刷新失败", en: "Risk status refresh failed")
        }
    }

    func refresh(force: Bool = false) async {
        if let running = refreshTask {
            if force {
                running.cancel()
                refreshGeneration &+= 1
            } else {
                await running.value
                return
            }
        }
        refreshGeneration &+= 1
        let gen = refreshGeneration
        isLoading = true
        let task = Task { @MainActor [weak self] in
            guard let self else { return }
            await self.performRefresh(force: force)
        }
        refreshTask = task
        await task.value
        if refreshGeneration == gen {
            isLoading = false
            refreshTask = nil
        }
    }

    private func performRefresh(force: Bool) async {
        let mode = accountMode
        let brokerAPI = IOSBrokerAPI(client: client)
        let riskAPI = APIRiskBFF(client: client)
        let journalAPI = IOSJournalAPI(client: client)

        if mode == .paper {
            async let accountCall: Void = loadSection("account") {
                let acc = try await brokerAPI.getPaperAccount()
                if mode == self.accountMode { self.paperAccount = acc }
            }
            async let positionsCall: Void = loadSection("positions") {
                let positions = try await brokerAPI.getPaperPositions(status: nil, refresh: force, limit: 100)
                if mode == self.accountMode { self.paperPositions = positions }
            }
            async let riskCall: Void = loadSection("risk") {
                let risk = try await riskAPI.getOverview()
                if mode == self.accountMode { self.riskOverview = risk }
            }
            async let journalCall: Void = loadSection("journal") {
                let journal = try await journalAPI.getOverview(accountMode: mode.rawValue)
                if mode == self.accountMode { self.journalOverview = journal }
            }
            _ = await (accountCall, positionsCall, riskCall, journalCall)
        } else {
            async let brokerCall: Void = loadSection("brokerOverview") {
                let ov = try await brokerAPI.getBrokerOverview()
                if mode == self.accountMode { self.brokerOverview = ov }
            }
            async let riskCall: Void = loadSection("risk") {
                let risk = try await riskAPI.getOverview()
                if mode == self.accountMode { self.riskOverview = risk }
            }
            async let journalCall: Void = loadSection("journal") {
                let journal = try await journalAPI.getOverview(accountMode: mode.rawValue)
                if mode == self.accountMode { self.journalOverview = journal }
            }
            _ = await (brokerCall, riskCall, journalCall)
        }

        guard !Task.isCancelled, mode == accountMode else { return }
        hasLoadedOnce = true
        lastUpdatedAt = Date()

        let accountKey = mode == .paper ? "account" : "brokerOverview"
        let accountFailed = sectionErrors[accountKey] != nil

        if !accountFailed {
            usingCachedData = false
            cachedSnapshot = nil
            loadError = nil
            persistSnapshot()
        } else if let snapshot = readCachedSnapshot(for: mode) {
            cachedSnapshot = snapshot
            usingCachedData = true
            loadError = nil
        } else {
            usingCachedData = false
            loadError = sectionErrors[accountKey] ?? L10n.zh("无法加载账户态势", en: "Unable to load account pulse")
        }
    }

    @MainActor
    private func loadSection(_ key: String, _ work: @MainActor () async throws -> Void) async {
        do {
            try await work()
            sectionErrors[key] = nil
        } catch {
            if Task.isCancelled || isCancellationError(error) { return }
            sectionErrors[key] = IOSActionErrorText.format(error)
        }
    }

    private func isCancellationError(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        return (error as? URLError)?.code == .cancelled
    }

    private static func scopedCacheKey(for mode: IOSAccountMode) -> String {
        "ios.pulseCacheSnapshot.v1.\(mode.rawValue)"
    }

    private func readCachedSnapshot(for mode: IOSAccountMode) -> IOSPulseCacheSnapshot? {
        if let loader = loadCachedSnapshot {
            guard let snap = loader(mode), snap.accountMode == mode.rawValue else { return nil }
            return snap
        }
        let defaults = UserDefaults.standard
        for key in [Self.scopedCacheKey(for: mode), "ios.pulseCacheSnapshot.v1"] {
            if let data = defaults.data(forKey: key),
               let snap = try? JSONDecoder().decode(IOSPulseCacheSnapshot.self, from: data),
               snap.accountMode == mode.rawValue {
                return snap
            }
        }
        return nil
    }

    private func persistSnapshot() {
        let snap = IOSPulseCacheSnapshot(
            accountMode: accountMode.rawValue,
            equity: equity,
            dailyPnl: dailyPnl,
            unrealizedPnl: unrealizedPnl,
            openPositionsCount: openTargets.count,
            riskState: riskState,
            savedAt: Date()
        )
        if let saver = saveCachedSnapshot {
            saver(snap)
        } else {
            if let data = try? JSONEncoder().encode(snap) {
                UserDefaults.standard.set(data, forKey: Self.scopedCacheKey(for: accountMode))
            }
        }
    }

    // MARK: - Position / Order Actions

    @discardableResult
    func closePosition(
        target: IOSPositionTarget,
        fraction: Double = 1.0,
        requiresBiometric: Bool,
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !actionInFlight, target.canClosePosition else { return false }
        actionInFlight = true
        defer { actionInFlight = false }

        if requiresBiometric {
            switch await biometricGate(L10n.zh("确认平仓 \(target.symbol)", en: "Confirm closing \(target.symbol)")) {
            case .success: break
            case .failure(let error):
                actionError = error.localizedDescription
                return false
            }
        }

        let service = IOSPositionActionService(client: client)
        do {
            switch target.kind {
            case .paperOpen:
                _ = try await service.closePaperPosition(target: target)
                paperPositions.removeAll { $0.id == target.id }
            case .brokerPosition:
                _ = try await service.closeOrReduceBrokerPosition(target: target, fraction: fraction)
                if fraction >= 0.999 {
                    brokerOverview?.positions.removeAll { $0.id == target.id }
                } else {
                    await refresh(force: false)
                }
            case .paperPending, .brokerOrder:
                return false
            }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func cancelOrder(
        target: IOSPositionTarget,
        requiresBiometric: Bool,
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !actionInFlight, target.canCancelOrder else { return false }
        actionInFlight = true
        defer { actionInFlight = false }

        if requiresBiometric {
            switch await biometricGate(L10n.zh("确认撤单 \(target.symbol)", en: "Confirm cancelling \(target.symbol)")) {
            case .success: break
            case .failure(let error):
                actionError = error.localizedDescription
                return false
            }
        }

        let service = IOSPositionActionService(client: client)
        do {
            switch target.kind {
            case .paperPending:
                try await service.cancelPaperPending(target: target)
                paperPositions.removeAll { $0.id == target.id }
            case .brokerOrder:
                try await service.cancelBrokerOrder(target: target)
                brokerOverview?.orders.removeAll { $0.id == target.id }
            case .paperOpen, .brokerPosition:
                return false
            }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }
}

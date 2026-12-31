import Foundation

@MainActor
@Observable
final class ShieldViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var riskOverview: RiskOverviewBFFResponse?
    var riskRules: RiskRulesResponse?
    var journal: IOSJournalOverviewResponse?

    var sectionErrors: [String: String] = [:]
    var loadError: String?
    var actionError: String?
    var statusMessage: String?
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false
    var isRiskActionBusy: Bool = false

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0
    @ObservationIgnored private let riskDebouncer = IOSDebouncer()

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        self.client = client
        self.accountMode = accountMode
    }

    var isInitialLoading: Bool {
        isLoading && riskOverview == nil && journal == nil && !hasLoadedOnce
    }

    var isManualBlocked: Bool {
        riskOverview?.activeLocks.contains { $0.lock == "manual_block" } ?? false
    }

    var isEmergencyLocked: Bool {
        riskOverview?.emergencyLocked ?? false
    }

    var activeLocks: [ActiveLockResponse] {
        riskOverview?.activeLocks ?? []
    }

    var guards: [RiskGuardResponse] {
        riskOverview?.guards ?? []
    }

    var trades: [IOSJournalTradeItem] {
        journal?.trades ?? []
    }

    var summary: IOSJournalSummary? {
        journal?.summary
    }

    var shouldShowTradesEmptyState: Bool {
        sectionErrors["journal"] == nil && hasLoadedOnce && trades.isEmpty
    }

    func configure(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        let modeChanged = self.accountMode != accountMode
        let changed = modeChanged || self.client.baseURL != client.baseURL
        self.client = client
        self.accountMode = accountMode
        if changed {
            cancelInFlight()
            sectionErrors = [:]
            loadError = nil
            actionError = nil
            if modeChanged { journal = nil }
        }
    }

    func cancelInFlight() {
        refreshTask?.cancel()
        refreshTask = nil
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

    func scheduleRiskRefresh() {
        riskDebouncer.schedule(after: 900) { [weak self] in
            await self?.refreshRisk()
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
            await self.performRefresh()
        }
        refreshTask = task
        await task.value
        if refreshGeneration == gen {
            isLoading = false
            refreshTask = nil
        }
    }

    private func performRefresh() async {
        let mode = accountMode
        async let riskCall: Void = runSection("risk") {
            self.riskOverview = try await APIRiskBFF(client: self.client).getOverview()
        }
        async let rulesCall: Void = runSection("rules") {
            self.riskRules = try await APIRiskBFF(client: self.client).getRiskRules()
        }
        async let journalCall: Void = runSection("journal") {
            let result = try await IOSJournalAPI(client: self.client).getOverview(accountMode: mode.rawValue)
            if mode == self.accountMode { self.journal = result }
        }
        _ = await (riskCall, rulesCall, journalCall)
        guard !Task.isCancelled else { return }
        hasLoadedOnce = true
        loadError = (sectionErrors["risk"] != nil && riskOverview == nil) ? sectionErrors["risk"] : nil
    }

    func refreshRisk() async {
        do {
            async let overviewCall: RiskOverviewBFFResponse = APIRiskBFF(client: client).getOverview()
            async let rulesCall: RiskRulesResponse = APIRiskBFF(client: client).getRiskRules()
            let (overview, rules) = try await (overviewCall, rulesCall)
            riskOverview = overview
            riskRules = rules
            sectionErrors["risk"] = nil
            sectionErrors["rules"] = nil
        } catch {
            if isCancelledError(error) { return }
            sectionErrors["risk"] = IOSActionErrorText.format(error)
        }
    }

    func refreshJournal() async {
        do {
            journal = try await IOSJournalAPI(client: client).getOverview(accountMode: accountMode.rawValue)
            sectionErrors["journal"] = nil
        } catch {
            if isCancelledError(error) { return }
            sectionErrors["journal"] = IOSActionErrorText.format(error)
        }
    }

    @MainActor
    private func runSection(_ key: String, _ work: @MainActor () async throws -> Void) async {
        do {
            try await work()
            sectionErrors[key] = nil
        } catch {
            if Task.isCancelled || isCancelledError(error) { return }
            sectionErrors[key] = IOSActionErrorText.format(error)
        }
    }

    @discardableResult
    func toggleBlockNewEntries(
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !isRiskActionBusy else { return false }
        isRiskActionBusy = true
        defer { isRiskActionBusy = false }

        let currentlyBlocked = isManualBlocked
        let reason = currentlyBlocked
            ? L10n.zh("解除禁止新开仓", en: "Unblock new entries")
            : L10n.zh("确认禁止新开仓", en: "Block new entries")
        switch await biometricGate(reason) {
        case .success: break
        case .failure(let error):
            actionError = error.localizedDescription
            return false
        }

        let api = APIRiskBFF(client: client)
        do {
            let resp = currentlyBlocked
                ? try await api.unblock()
                : try await api.blockNewEntries(reason: "ios_shield_manual")
            if riskOverview != nil {
                riskOverview?.activeLocks = resp.activeLocks
            }
            await refreshRisk()
            actionError = nil
            statusMessage = currentlyBlocked ? L10n.zh("已解除禁止新开仓", en: "Unblocked") : L10n.zh("已禁止新开仓", en: "Blocked")
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    /// Global emergency stop: calls ONLY POST /api/v2/emergency/stop (never blockNewEntries).
    @discardableResult
    func emergencyStop(
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !isRiskActionBusy else { return false }
        isRiskActionBusy = true
        defer { isRiskActionBusy = false }

        switch await biometricGate(L10n.zh("确认全局急停", en: "Confirm emergency stop")) {
        case .success: break
        case .failure(let error):
            actionError = error.localizedDescription
            return false
        }

        do {
            let result = try await APIEmergency(client: client).emergencyStop(reason: "ios_manual_emergency_stop")
            await refreshRisk()
            actionError = nil
            statusMessage = result.message
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func saveJournalTag(
        trade: IOSJournalTradeItem,
        setupTag: String?,
        mistakeTags: [String],
        notes: String
    ) async -> Bool {
        guard !isRiskActionBusy else { return false }
        isRiskActionBusy = true
        defer { isRiskActionBusy = false }
        do {
            _ = try await IOSJournalAPI(client: client).upsertTag(
                trade: trade,
                setupTag: setupTag,
                mistakeTags: mistakeTags,
                notes: notes
            )
            await refreshJournal()
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    private func isCancelledError(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        return (error as? URLError)?.code == .cancelled
    }
}

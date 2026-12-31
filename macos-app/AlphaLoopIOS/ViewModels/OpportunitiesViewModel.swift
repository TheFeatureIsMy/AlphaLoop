import Foundation

@MainActor
@Observable
final class OpportunitiesViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var signals: [IOSSignalItem] = []
    var newsDigest: IOSHotspotsAIDigestResponse?
    var scannerSnapshot: IOSScannerSnapshotResponse?
    var scanHits: [IOSScannerHitItem] = []
    var radar: IOSRadarOverviewResponse?
    var alerts: [IOSAlertRule] = []
    var researchRuns: [IOSResearchRunItem] = []

    var sectionErrors: [String: String] = [:]
    var loadError: String?
    var actionError: String?
    var statusMessage: String?
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false
    var actionBusy: Bool = false
    var alertBusyIDs: Set<Int> = []
    var researchBusy: Bool = false
    var activeSegment: IOSOpportunitiesSegment = .signals

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0
    @ObservationIgnored private let signalDebouncer = IOSDebouncer()
    @ObservationIgnored private let riskDebouncer = IOSDebouncer()

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        self.client = client
        self.accountMode = accountMode
    }

    func configure(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        let changed = self.accountMode != accountMode || self.client.baseURL != client.baseURL
        self.client = client
        self.accountMode = accountMode
        if changed {
            cancelInFlight()
            sectionErrors = [:]
            loadError = nil
            actionError = nil
        }
    }

    var isInitialLoading: Bool {
        isLoading && !hasLoadedOnce && signals.isEmpty && alerts.isEmpty
    }

    var shouldShowSignalsEmptyState: Bool {
        sectionErrors["signals"] == nil && hasLoadedOnce && signals.isEmpty
    }

    var shouldShowAlertsEmptyState: Bool {
        sectionErrors["alerts"] == nil && hasLoadedOnce && alerts.isEmpty
    }

    func cancelInFlight() {
        refreshTask?.cancel()
        refreshTask = nil
        signalDebouncer.cancel()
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

    func scheduleSignalRefresh() {
        signalDebouncer.schedule(after: 900) { [weak self] in
            await self?.refreshSignalsDomain()
        }
    }

    func scheduleRiskRefresh() {
        riskDebouncer.schedule(after: 900) { [weak self] in
            await self?.refreshAlerts()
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
        async let signalsCall: Void = runSection("signals") {
            self.signals = try await IOSSignalAPI(client: self.client).getSignals(limit: 50)
        }
        async let alertsCall: Void = runSection("alerts") {
            self.alerts = try await IOSAlertAPI(client: self.client).getAlerts()
        }

        switch activeSegment {
        case .signals:
            async let researchCall: Void = runSection("research") {
                self.researchRuns = try await IOSResearchAPI(client: self.client).getResearchRuns(limit: 10)
            }
            _ = await (signalsCall, alertsCall, researchCall)
        case .news:
            async let newsCall: Void = runSection("news") {
                self.newsDigest = try await IOSMarketAPI(client: self.client).getNewsDigest(limit: 25)
            }
            _ = await (signalsCall, alertsCall, newsCall)
        case .radar:
            async let scannerCall: Void = runSection("scanner") {
                self.scannerSnapshot = try await IOSMarketAPI(client: self.client).getScannerSnapshot(limit: 30)
            }
            async let radarCall: Void = runSection("radar") {
                self.radar = try await IOSMarketAPI(client: self.client).getRadar()
            }
            _ = await (signalsCall, alertsCall, scannerCall, radarCall)
        case .alerts:
            _ = await (signalsCall, alertsCall)
        }

        guard !Task.isCancelled else { return }
        hasLoadedOnce = true
        loadError = sectionErrors["signals"] != nil && signals.isEmpty && activeSegment == .signals
            ? sectionErrors["signals"]
            : nil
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

    // MARK: - Domain-only Refreshes (for debounced WS invalidation)

    func refreshSignalsDomain() async {
        do {
            signals = try await IOSSignalAPI(client: client).getSignals(limit: 50)
            sectionErrors["signals"] = nil
        } catch {
            if isCancelledError(error) { return }
            sectionErrors["signals"] = IOSActionErrorText.format(error)
        }
    }

    func refreshAlerts() async {
        do {
            alerts = try await IOSAlertAPI(client: client).getAlerts()
            sectionErrors["alerts"] = nil
        } catch {
            if isCancelledError(error) { return }
            sectionErrors["alerts"] = IOSActionErrorText.format(error)
        }
    }

    // MARK: - Alert CRUD (Optimistic toggle with rollback; delete only on success)

    @discardableResult
    func createAlert(
        symbol: String,
        condition: IOSAlertCondition,
        threshold: Double,
        note: String = "",
        cooldownMinutes: Int = 30
    ) async -> Bool {
        do {
            let created = try await IOSAlertAPI(client: client).createAlert(
                symbol: symbol,
                conditionType: condition.rawValue,
                threshold: threshold,
                note: note,
                cooldownMinutes: cooldownMinutes
            )
            alerts.insert(created, at: 0)
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func toggleAlert(_ rule: IOSAlertRule) async -> Bool {
        guard !alertBusyIDs.contains(rule.id) else { return false }
        alertBusyIDs.insert(rule.id)
        defer { alertBusyIDs.remove(rule.id) }

        let previousEnabled = alerts.first(where: { $0.id == rule.id })?.enabled ?? rule.enabled
        let nextEnabled = !previousEnabled
        if let idx = alerts.firstIndex(where: { $0.id == rule.id }) {
            alerts[idx].enabled = nextEnabled
        }

        do {
            let updated = try await IOSAlertAPI(client: client).setAlertEnabled(id: rule.id, enabled: nextEnabled)
            if let idx = alerts.firstIndex(where: { $0.id == rule.id }) {
                alerts[idx] = updated
            }
            actionError = nil
            return true
        } catch {
            if let idx = alerts.firstIndex(where: { $0.id == rule.id }) {
                alerts[idx].enabled = previousEnabled
            }
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func deleteAlert(_ rule: IOSAlertRule) async -> Bool {
        guard !alertBusyIDs.contains(rule.id) else { return false }
        alertBusyIDs.insert(rule.id)
        defer { alertBusyIDs.remove(rule.id) }

        do {
            try await IOSAlertAPI(client: client).deleteAlert(id: rule.id)
            alerts.removeAll { $0.id == rule.id }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    // MARK: - Signal & Research Actions

    @discardableResult
    func observePaper(_ signal: IOSSignalItem) async -> Bool {
        guard !actionBusy else { return false }
        actionBusy = true
        defer { actionBusy = false }
        do {
            let updated = try await IOSSignalAPI(client: client).observePaper(id: signal.id)
            if let idx = signals.firstIndex(where: { $0.id == updated.id }) { signals[idx] = updated }
            statusMessage = L10n.zh("已加入模拟观察仓", en: "Added to paper positions")
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func archiveSignal(_ signal: IOSSignalItem) async -> Bool {
        guard !actionBusy else { return false }
        actionBusy = true
        defer { actionBusy = false }
        do {
            _ = try await IOSSignalAPI(client: client).archiveSignal(id: signal.id)
            signals.removeAll { $0.id == signal.id }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func pushTicket(_ signal: IOSSignalItem) async -> Bool {
        guard !actionBusy else { return false }
        actionBusy = true
        defer { actionBusy = false }
        do {
            let resp = try await IOSSignalAPI(client: client).pushOrderTicket(id: signal.id)
            statusMessage = L10n.zh(
                "挂单票已推送（Bark \(resp.sent == true ? "已发送" : "未发送")）",
                en: "Ticket pushed (Bark \(resp.sent == true ? "sent" : "not sent"))"
            )
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func runScan(presetId: String = "volume_surge") async -> Bool {
        guard !actionBusy else { return false }
        actionBusy = true
        defer { actionBusy = false }
        do {
            let resp = try await IOSMarketAPI(client: client).runMarketScan(presetId: presetId)
            scanHits = resp.hits ?? []
            sectionErrors["scan"] = nil
            actionError = nil
            return true
        } catch {
            sectionErrors["scan"] = IOSActionErrorText.format(error)
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func launchResearch(symbol: String, horizon: String) async -> Bool {
        guard !researchBusy else { return false }
        researchBusy = true
        defer { researchBusy = false }
        do {
            let api = IOSResearchAPI(client: client)
            _ = try await api.launchAIResearch(symbol: symbol, horizon: horizon)
            researchRuns = try await api.getResearchRuns(limit: 10)
            sectionErrors["research"] = nil
            statusMessage = L10n.zh("AI 研判已提交并执行完成", en: "AI research submitted and executed")
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func autoDiscover(openPaper: Bool = true) async -> Bool {
        guard !actionBusy else { return false }
        actionBusy = true
        defer { actionBusy = false }
        do {
            let resp = try await IOSSignalAPI(client: client).autoDiscover(openPaper: openPaper)
            statusMessage = L10n.zh(
                "自动发现新增 \(resp.createdCount ?? 0) 条信号",
                en: "Discovered \(resp.createdCount ?? 0) new signals"
            )
            actionError = nil
            await refreshSignalsDomain()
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

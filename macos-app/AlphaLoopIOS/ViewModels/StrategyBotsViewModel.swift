import Foundation

@MainActor
@Observable
final class StrategyBotsViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var deployments: [IOSDeploymentItem] = []
    var runs: [IOSStrategyRunItem] = []
    var ledgerEvents: [IOSStrategyRunLedgerEvent] = []

    var sectionErrors: [String: String] = [:]
    var loadError: String?
    var actionError: String?
    var statusMessage: String?
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false
    var busyDeploymentId: Int?
    var isDiscovering: Bool = false

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0
    @ObservationIgnored private let debouncer = IOSDebouncer()

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        self.client = client
        self.accountMode = accountMode
    }

    /// Spec §6.2 strict two-channel filter. NEVER falls back across channels.
    static func filterDeployments(_ deployments: [IOSDeploymentItem], mode: IOSAccountMode) -> [IOSDeploymentItem] {
        deployments.filter { dep in
            let provider = dep.brokerProvider.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let execMode = dep.executionMode?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            switch mode {
            case .paper:
                return (execMode ?? "paper") == "paper" && provider != "live"
            case .live:
                return execMode != "paper" && provider != "paper"
            }
        }
    }

    var modeDeployments: [IOSDeploymentItem] {
        Self.filterDeployments(deployments, mode: accountMode)
    }

    var shouldShowEmptyState: Bool {
        sectionErrors["deployments"] == nil && hasLoadedOnce && modeDeployments.isEmpty
    }

    var modeRuns: [IOSStrategyRunItem] {
        runs.filter { run in
            let isPaper = run.mode.lowercased() == "paper"
            return accountMode == .paper ? isPaper : !isPaper
        }
    }

    var runningBotsCount: Int {
        modeDeployments.filter { isRunning($0.status) }.count
    }

    var totalRealizedPnl: Double {
        modeDeployments.reduce(0) { $0 + ($1.realizedPnl ?? 0) }
    }

    func isRunning(_ status: String) -> Bool {
        ["active", "running", "live"].contains(status.lowercased())
    }

    func configure(client: any NetworkClientProtocol, accountMode: IOSAccountMode) {
        let changed = self.accountMode != accountMode || self.client.baseURL != client.baseURL
        self.client = client
        self.accountMode = accountMode
        if changed {
            refreshTask?.cancel()
            refreshTask = nil
            debouncer.cancel()
            refreshGeneration &+= 1
            isLoading = false
            hasLoadedOnce = false
            sectionErrors = [:]
            loadError = nil
            actionError = nil
            ledgerEvents = []
        }
    }

    func cancelInFlight() {
        refreshTask?.cancel()
        refreshTask = nil
        debouncer.cancel()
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

    func scheduleRefresh() {
        debouncer.schedule(after: 900) { [weak self] in
            await self?.refresh(force: false)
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
        let api = IOSDeploymentAPI(client: client)
        async let deploymentsTask: [IOSDeploymentItem] = api.getDeployments()
        async let runsTask: [IOSStrategyRunItem] = api.getStrategyRuns(limit: 30)

        do {
            let list = try await deploymentsTask
            if !Task.isCancelled {
                deployments = list
                sectionErrors["deployments"] = nil
            }
        } catch {
            if !Task.isCancelled, !isCancelledError(error) {
                sectionErrors["deployments"] = IOSActionErrorText.format(error)
            }
        }

        var loadedRuns: [IOSStrategyRunItem]?
        do {
            let list = try await runsTask
            if !Task.isCancelled {
                runs = list
                loadedRuns = list
                sectionErrors["runs"] = nil
            }
        } catch {
            if !Task.isCancelled, !isCancelledError(error) {
                sectionErrors["runs"] = IOSActionErrorText.format(error)
            }
        }

        if !Task.isCancelled, let modeRun = (loadedRuns ?? runs).first(where: {
            let isPaper = $0.mode.lowercased() == "paper"
            return (accountMode == .paper ? isPaper : !isPaper) && UUID(uuidString: $0.id) != nil
        }) {
            do {
                let events = try await api.getStrategyRunLedger(runId: modeRun.id, limit: 20)
                if !Task.isCancelled {
                    ledgerEvents = events
                    sectionErrors["ledger"] = nil
                }
            } catch {
                if !Task.isCancelled, !isCancelledError(error) {
                    sectionErrors["ledger"] = IOSActionErrorText.format(error)
                }
            }
        } else {
            ledgerEvents = []
        }

        if !Task.isCancelled {
            hasLoadedOnce = true
            loadError = sectionErrors["deployments"] != nil && deployments.isEmpty
                ? sectionErrors["deployments"]
                : nil
        }
    }

    @discardableResult
    func controlDeployment(id: Int, action: String) async -> Bool {
        guard IOSDeploymentAPI.allowedActions.contains(action), busyDeploymentId == nil else { return false }
        busyDeploymentId = id
        defer { busyDeploymentId = nil }
        let api = IOSDeploymentAPI(client: client)
        do {
            let resp = try await api.controlDeployment(id: id, action: action)
            if let updated = resp.deployment, let idx = deployments.firstIndex(where: { $0.id == id }) {
                deployments[idx] = updated
            } else {
                await refresh(force: true)
            }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func autoDiscover(openPaper: Bool = true) async -> Bool {
        guard !isDiscovering else { return false }
        isDiscovering = true
        defer { isDiscovering = false }
        do {
            let resp = try await IOSSignalAPI(client: client).autoDiscover(openPaper: openPaper)
            statusMessage = L10n.zh(
                "AI 自动发现完成：新增 \(resp.createdCount ?? 0) 条信号，模拟开仓 \(resp.paperOpened ?? 0) 笔",
                en: "Discovery finished: \(resp.createdCount ?? 0) signals, \(resp.paperOpened ?? 0) paper opened"
            )
            actionError = nil
            await refresh(force: true)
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

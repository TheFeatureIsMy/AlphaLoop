import Foundation

@MainActor
@Observable
final class SignalDetailViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    let signalId: String
    var signal: IOSSignalItem?

    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false
    var loadError: String?
    var sectionErrors: [String: String] = [:]
    var actionError: String?
    var isActionBusy: Bool = false
    var statusMessage: String?

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0

    init(
        client: any NetworkClientProtocol,
        accountMode: IOSAccountMode,
        signalId: String,
        initialSignal: IOSSignalItem? = nil
    ) {
        self.client = client
        self.accountMode = accountMode
        self.signalId = signalId
        self.signal = initialSignal
    }

    var isInitialLoading: Bool {
        isLoading && signal == nil && !hasLoadedOnce
    }

    func runLifecycle(client: any NetworkClientProtocol, accountMode: IOSAccountMode) async {
        self.client = client
        self.accountMode = accountMode
        await refresh(force: true)
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(20))
            guard !Task.isCancelled else { break }
            await refresh(force: false)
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
            do {
                let item = try await IOSSignalAPI(client: self.client).getSignal(id: self.signalId)
                self.signal = item
                self.loadError = nil
                self.sectionErrors["detail"] = nil
                self.hasLoadedOnce = true
            } catch {
                if !Task.isCancelled, !self.isCancelledError(error) {
                    let msg = IOSActionErrorText.format(error)
                    self.sectionErrors["detail"] = msg
                    if self.signal == nil { self.loadError = msg }
                }
            }
        }
        refreshTask = task
        await task.value
        if refreshGeneration == gen {
            isLoading = false
            refreshTask = nil
        }
    }

    func followDraft() -> IOSFollowDraft? {
        signal.map(IOSFollowDraft.fromSignal)
    }

    @discardableResult
    func observePaper(sizeUsdt: Double = 1000) async -> Bool {
        guard !isActionBusy else { return false }
        isActionBusy = true
        defer { isActionBusy = false }
        do {
            let updated = try await IOSSignalAPI(client: client).observePaper(id: signalId, sizeUsdt: sizeUsdt)
            signal = updated
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func pushTicket() async -> Bool {
        guard !isActionBusy else { return false }
        isActionBusy = true
        defer { isActionBusy = false }
        do {
            let resp = try await IOSSignalAPI(client: client).pushOrderTicket(id: signalId)
            if let t = resp.ticket {
                statusMessage = L10n.zh(
                    "挂单票已推送：\(t.symbol) \(t.sideLabel ?? "") 限价 \(t.limitPrice.map(IOSThemeFreeFormat.price) ?? "—")",
                    en: "Ticket pushed: \(t.symbol) \(t.sideLabel ?? "") limit \(t.limitPrice.map(IOSThemeFreeFormat.price) ?? "—")"
                )
            } else {
                statusMessage = L10n.zh("挂单票已推送至 Bark 与站内信", en: "Ticket pushed to Bark & inbox")
            }
            actionError = nil
            return true
        } catch {
            actionError = IOSActionErrorText.format(error)
            return false
        }
    }

    @discardableResult
    func archive() async -> Bool {
        guard !isActionBusy else { return false }
        isActionBusy = true
        defer { isActionBusy = false }
        do {
            signal = try await IOSSignalAPI(client: client).archiveSignal(id: signalId)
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

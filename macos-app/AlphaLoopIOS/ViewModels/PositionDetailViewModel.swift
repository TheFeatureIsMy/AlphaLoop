import Foundation

@MainActor
@Observable
final class PositionDetailViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var target: IOSPositionTarget
    var positionGone: Bool = false
    var isBusy: Bool = false
    var actionError: String?
    var sectionErrors: [String: String] = [:]
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode, target: IOSPositionTarget) {
        self.client = client
        self.accountMode = accountMode
        self.target = target
    }

    static func requiresBiometric(
        target: IOSPositionTarget,
        accountMode: IOSAccountMode,
        biometricLiveGate: Bool
    ) -> Bool {
        accountMode == .live && !target.isPaper && biometricLiveGate
    }

    var isInitialLoading: Bool {
        isLoading && !hasLoadedOnce
    }

    func cancelInFlight() {
        refreshTask?.cancel()
        refreshTask = nil
        refreshGeneration &+= 1
        isLoading = false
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
        let currentKind = target.kind
        let currentId = target.id
        let currentOrderId = target.orderId
        do {
            switch currentKind {
            case .paperOpen, .paperPending:
                let positions = try await IOSBrokerAPI(client: client).getPaperPositions(status: nil, refresh: force, limit: 100)
                guard !Task.isCancelled else { return }
                if let match = positions.first(where: { $0.id == currentId }),
                   let rebuilt = IOSPositionTarget.from(paper: match),
                   rebuilt.kind == currentKind {
                    target = rebuilt
                    positionGone = false
                } else {
                    positionGone = true
                }
            case .brokerPosition:
                let overview = try await IOSBrokerAPI(client: client).getBrokerOverview()
                guard !Task.isCancelled else { return }
                if let match = overview.positions.first(where: { $0.id == currentId }) {
                    target = IOSPositionTarget.from(broker: match)
                    positionGone = false
                } else {
                    positionGone = true
                }
            case .brokerOrder:
                let overview = try await IOSBrokerAPI(client: client).getBrokerOverview()
                guard !Task.isCancelled else { return }
                let openOrders = overview.orders.filter { IOSPositionTarget.isOpenBrokerOrder($0.status) }
                if let match = openOrders.first(where: {
                    ($0.orderId == currentOrderId && currentOrderId != nil) || $0.id == currentId
                }) {
                    target = IOSPositionTarget.from(order: match)
                    positionGone = false
                } else {
                    positionGone = true
                }
            }
            sectionErrors["position"] = nil
            hasLoadedOnce = true
        } catch {
            if Task.isCancelled || isCancelledError(error) { return }
            sectionErrors["position"] = IOSActionErrorText.format(error)
            hasLoadedOnce = true
        }
    }

    @discardableResult
    func closePosition(
        fraction: Double = 1.0,
        requiresBiometric: Bool,
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !isBusy, target.canClosePosition, !positionGone else { return false }
        isBusy = true
        defer { isBusy = false }

        let current = target
        if requiresBiometric {
            switch await biometricGate(L10n.zh("确认平仓 \(current.symbol)", en: "Confirm closing \(current.symbol)")) {
            case .success: break
            case .failure(let error):
                actionError = error.localizedDescription
                return false
            }
        }

        let service = IOSPositionActionService(client: client)
        do {
            switch current.kind {
            case .paperOpen:
                _ = try await service.closePaperPosition(target: current)
                positionGone = true
            case .brokerPosition:
                _ = try await service.closeOrReduceBrokerPosition(target: current, fraction: fraction)
                if fraction >= 0.999 {
                    positionGone = true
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
        requiresBiometric: Bool,
        biometricGate: @escaping @MainActor (String) async -> Result<Void, Error>
    ) async -> Bool {
        guard !isBusy, target.canCancelOrder, !positionGone else { return false }
        isBusy = true
        defer { isBusy = false }

        let current = target
        if requiresBiometric {
            switch await biometricGate(L10n.zh("确认撤单 \(current.symbol)", en: "Confirm cancelling \(current.symbol)")) {
            case .success: break
            case .failure(let error):
                actionError = error.localizedDescription
                return false
            }
        }

        do {
            switch current.kind {
            case .paperPending:
                try await IOSPositionActionService(client: client).cancelPaperPending(target: current)
                positionGone = true
            case .brokerOrder:
                try await IOSPositionActionService(client: client).cancelBrokerOrder(target: current)
                positionGone = true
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

    private func isCancelledError(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        return (error as? URLError)?.code == .cancelled
    }
}

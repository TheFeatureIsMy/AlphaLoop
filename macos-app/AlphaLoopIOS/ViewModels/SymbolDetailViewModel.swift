import Foundation

@MainActor
@Observable
final class SymbolDetailViewModel {
    private(set) var client: any NetworkClientProtocol
    private(set) var accountMode: IOSAccountMode

    var inspection: IOSSymbolInspection
    var symbol: String { inspection.symbol }

    var candles: [IOSCandleBar] = []
    var timeframe: String = "15m"
    var signals: [IOSSignalItem] = []
    var tapeItem: IOSMarketTapeItem?

    var sectionErrors: [String: String] = [:]
    var loadError: String?
    var actionError: String?
    var isLoading: Bool = false
    var hasLoadedOnce: Bool = false

    @ObservationIgnored private var refreshTask: Task<Void, Never>?
    @ObservationIgnored private var refreshGeneration = 0

    init(client: any NetworkClientProtocol, accountMode: IOSAccountMode, inspection: IOSSymbolInspection) {
        self.client = client
        self.accountMode = accountMode
        self.inspection = inspection
    }

    convenience init(client: any NetworkClientProtocol, accountMode: IOSAccountMode, symbol: String) {
        self.init(client: client, accountMode: accountMode, inspection: IOSSymbolInspection(symbol: symbol))
    }

    var isInitialLoading: Bool {
        isLoading && candles.isEmpty && !hasLoadedOnce
    }

    var lastPrice: Double {
        if let tape = tapeItem?.last, tape > 0 { return tape }
        if let close = candles.last?.close, close > 0 { return close }
        return inspection.entryPrice ?? 0
    }

    var changePct: Double {
        if let pct = tapeItem?.changePct { return pct }
        guard let first = candles.first, let last = candles.last, first.open > 0 else { return 0 }
        return (last.close - first.open) / first.open * 100.0
    }

    var latestSignal: IOSSignalItem? { signals.first }

    var shouldShowCandlesEmptyState: Bool {
        sectionErrors["candles"] == nil && hasLoadedOnce && candles.isEmpty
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
        let marketAPI = IOSMarketAPI(client: client)
        let signalAPI = IOSSignalAPI(client: client)
        let sym = symbol
        let tf = timeframe

        async let candlesCall: Void = runSection("candles") {
            let bars = try await marketAPI.getCandles(symbol: sym, timeframe: tf, limit: 120)
            if sym == self.symbol, tf == self.timeframe { self.candles = bars }
        }
        async let signalsCall: Void = runSection("signals") {
            let list = try await signalAPI.getSignals(symbol: sym, days: 30, limit: 20)
            if sym == self.symbol { self.signals = list }
        }
        async let tapeCall: Void = runSection("tape") {
            let tape = try await marketAPI.getMarketTape()
            let matched = tape.items.first { $0.symbol.uppercased() == sym.uppercased() }
            if sym == self.symbol { self.tapeItem = matched }
        }
        _ = await (candlesCall, signalsCall, tapeCall)

        guard !Task.isCancelled else { return }
        hasLoadedOnce = true
        loadError = (sectionErrors["candles"] != nil && candles.isEmpty) ? sectionErrors["candles"] : nil
    }

    func changeTimeframe(_ tf: String) async {
        guard IOSMarketAPI.allowedTimeframes.contains(tf), tf != timeframe else { return }
        timeframe = tf
        await refreshCandles()
    }

    func refreshCandles() async {
        let tf = timeframe
        let sym = symbol
        do {
            let bars = try await IOSMarketAPI(client: client).getCandles(symbol: sym, timeframe: tf, limit: 120)
            guard !Task.isCancelled, sym == symbol, tf == timeframe else { return }
            candles = bars
            sectionErrors["candles"] = nil
        } catch {
            if isCancelledError(error) { return }
            sectionErrors["candles"] = IOSActionErrorText.format(error)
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

    private func isCancelledError(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        return (error as? URLError)?.code == .cancelled
    }
}

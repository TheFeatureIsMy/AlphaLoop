import SwiftUI

struct IOSTradeView: View {
    @Bindable var env: IOSAppEnvironment
    @Environment(\.scenePhase) private var scenePhase

    @State private var segment = 0
    @State private var paperAccount: IOSPaperAccountSummary?
    @State private var paperPositions: [IOSPaperPositionItem] = []
    @State private var liveData: OrdersPositionsBFFResponse?
    @State private var deployments: [IOSMobileDeployment] = []
    @State private var showQuickOrder = false
    @State private var confirmBatchAction: BatchAction?
    @State private var selectedPaperClose: IOSPaperPositionItem?
    @State private var selectedLiveClose: PositionBFFResponse?
    @State private var isLoading = false
    @State private var busy = false
    @State private var toastMsg: String?
    @State private var errorMsg: String?

    enum BatchAction: String, Identifiable {
        case cancelAll, closeAll
        var id: String { rawValue }
        var title: String {
            switch self {
            case .cancelAll: return "撤销当前全部挂单？"
            case .closeAll: return "市价平掉全部持仓？"
            }
        }
    }

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }
    private var execAPI: APIExecutionBFF { APIExecutionBFF(client: env.client) }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        headerRow
                        compactAssetRibbon

                        Picker("交易台", selection: $segment) {
                            Text("持仓 (\(openPositionsCount))").tag(0)
                            Text("挂单 (\(pendingOrdersCount))").tag(1)
                            Text("托管 (\(deployments.count))").tag(2)
                        }
                        .pickerStyle(.segmented)

                        if let toastMsg {
                            Text(toastMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 12)
                        }

                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
                        }

                        if segment == 0 {
                            positionsSection
                        } else if segment == 1 {
                            ordersSection
                        } else {
                            deploymentsSection
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 10)
                    .padding(.bottom, 96)
                }
                .refreshable { await loadAll() }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)-\(scenePhase)") {
                guard scenePhase == .active else { return }
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(15))
                    guard !Task.isCancelled else { break }
                    await loadAll()
                }
            }
            .onChange(of: env.quickOrderDraft) { _, draft in
                if draft != nil {
                    showQuickOrder = true
                }
            }
            .sheet(isPresented: $showQuickOrder, onDismiss: { env.quickOrderDraft = nil }) {
                IOSQuickOrderSheet(
                    env: env,
                    initialDraft: env.quickOrderDraft,
                    accountEquity: paperAccount?.equity ?? 100_000
                ) { message in
                    toastMsg = message
                    Task { await loadAll() }
                }
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
            }
            .confirmationDialog(
                confirmBatchAction?.title ?? "",
                isPresented: Binding(get: { confirmBatchAction != nil }, set: { if !$0 { confirmBatchAction = nil } }),
                titleVisibility: .visible
            ) {
                if let action = confirmBatchAction {
                    Button(action == .cancelAll ? "确认全部撤单" : "确认全部市价平仓", role: .destructive) {
                        Task { await executeBatch(action) }
                    }
                }
                Button("取消", role: .cancel) {}
            }
            .confirmationDialog(
                selectedPaperClose.map { "市价平掉 \($0.symbol) 模拟仓位？" } ?? "",
                isPresented: Binding(get: { selectedPaperClose != nil }, set: { if !$0 { selectedPaperClose = nil } }),
                titleVisibility: .visible
            ) {
                if let pos = selectedPaperClose {
                    Button("确认市价平仓", role: .destructive) {
                        Task { await closePaper(pos) }
                    }
                }
                Button("取消", role: .cancel) {}
            }
            .confirmationDialog(
                selectedLiveClose.map { "市价平掉 \($0.symbol) 实盘/券商仓位？" } ?? "",
                isPresented: Binding(get: { selectedLiveClose != nil }, set: { if !$0 { selectedLiveClose = nil } }),
                titleVisibility: .visible
            ) {
                if let pos = selectedLiveClose {
                    Button("Face ID / 确认平仓", role: .destructive) {
                        Task { await closeLive(pos) }
                    }
                }
                Button("取消", role: .cancel) {}
            }
            .overlay {
                if busy {
                    ProgressView().padding(18).background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
                }
            }
        }
    }

    // MARK: - Header & Asset Ribbon

    private var headerRow: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                IOSSectionLabel(text: "Unified OMS · \(env.accountMode.shortLabel)")
                Text("交易")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            Button {
                showQuickOrder = true
            } label: {
                Label("快捷下单", systemImage: "plus")
                    .font(.system(size: 13, weight: .bold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .background(env.accountMode.accentColor)
                    .foregroundStyle(IOSTheme.onAccent)
                    .clipShape(Capsule())
            }
        }
    }

    private var compactAssetRibbon: some View {
        let equity = env.accountMode == .paper ? (paperAccount?.equity ?? 0) : 0
        let available = env.accountMode == .paper ? (paperAccount?.buyingPower ?? 0) : 0
        let unrealized = env.accountMode == .paper
            ? (paperAccount?.unrealizedPnl ?? 0)
            : (liveData?.positions.reduce(0) { $0 + $1.unrealizedPnl } ?? 0)

        return HStack(spacing: 8) {
            ribbonTile("模式", env.accountMode.displayName, env.accountMode.accentColor)
            if env.accountMode == .paper {
                ribbonTile("总权益", IOSTheme.formatUSD(equity), IOSTheme.text)
                ribbonTile("可用", IOSTheme.formatUSD(available), IOSTheme.textSecondary)
            }
            ribbonTile("浮盈", IOSTheme.formatUSD(unrealized, signed: true), env.gainColor(for: unrealized))
        }
        .iosCard(accentBorder: env.accountMode.accentColor.opacity(0.28), padding: 12)
    }

    private func ribbonTile(_ k: String, _ v: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(k).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
            Text(v)
                .font(.system(size: 12.5, weight: .bold, design: .monospaced))
                .foregroundStyle(color)
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Positions Section

    @ViewBuilder
    private var positionsSection: some View {
        if env.accountMode == .paper {
            let openRows = paperPositions.filter { $0.status == "open" }
            if openRows.isEmpty {
                emptyCard("暂无模拟持仓", "点击右上角「快捷下单」或从情报页一键模拟跟踪。")
            } else {
                ForEach(openRows) { pos in
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text(pos.symbol)
                                .font(.system(size: 16, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            ObsidianPill(
                                text: pos.side.uppercased(),
                                color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                            )
                            Spacer()
                            VStack(alignment: .trailing, spacing: 1) {
                                Text(IOSTheme.formatUSD(pos.pnlUsdt, signed: true))
                                    .font(IOSTheme.monoMetric)
                                    .foregroundStyle(env.gainColor(for: pos.pnlUsdt))
                                    .monospacedDigit()
                                Text(IOSTheme.formatPct(pos.pnlPct))
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(env.gainColor(for: pos.pnlPct))
                                    .monospacedDigit()
                            }
                        }

                        HStack {
                            Text("开仓 \(IOSTheme.formatPrice(pos.entryPrice))  ·  现价 \(IOSTheme.formatPrice(pos.currentPrice))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .monospacedDigit()
                            Spacer()
                            Text("名义 \(IOSTheme.formatUSD(pos.sizeUsdt))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                                .monospacedDigit()
                        }

                        IOSSLTPProgressBar(
                            entry: pos.entryPrice,
                            current: pos.currentPrice,
                            stopLoss: pos.stopLoss,
                            takeProfit: pos.takeProfit,
                            side: pos.side
                        )

                        Button(role: .destructive) {
                            selectedPaperClose = pos
                        } label: {
                            Text("市价平仓")
                                .font(.system(size: 12.5, weight: .bold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 8)
                                .background(IOSTheme.bear.opacity(0.14))
                                .foregroundStyle(IOSTheme.bear)
                                .clipShape(RoundedRectangle(cornerRadius: 8))
                        }
                    }
                    .iosCard()
                }
            }
        } else {
            let livePos = liveData?.positions ?? []
            if !livePos.isEmpty {
                Button(role: .destructive) {
                    confirmBatchAction = .closeAll
                } label: {
                    Label("全部市价平仓 (\(livePos.count))", systemImage: "xmark.circle.fill")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(IOSTheme.bear.opacity(0.16))
                        .foregroundStyle(IOSTheme.bear)
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                }
            }

            if livePos.isEmpty {
                emptyCard("暂无实盘/券商持仓", "当前直连券商与执行引擎没有活跃持仓。")
            } else {
                ForEach(livePos) { pos in
                    VStack(alignment: .leading, spacing: 10) {
                        HStack {
                            Text(pos.symbol)
                                .font(.system(size: 16, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            ObsidianPill(
                                text: pos.side.uppercased(),
                                color: pos.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                            )
                            Spacer()
                            Text(IOSTheme.formatUSD(pos.unrealizedPnl, signed: true))
                                .font(IOSTheme.monoMetric)
                                .foregroundStyle(env.gainColor(for: pos.unrealizedPnl))
                                .monospacedDigit()
                        }
                        HStack {
                            Text("数量 \(String(format: "%.4g", pos.quantity)) · 均价 \(IOSTheme.formatPrice(pos.avgEntryPrice)) → \(IOSTheme.formatPrice(pos.currentPrice))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .monospacedDigit()
                            Spacer()
                            Button("平仓", role: .destructive) {
                                selectedLiveClose = pos
                            }
                            .font(.system(size: 12, weight: .bold))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(IOSTheme.bear.opacity(0.16))
                            .foregroundStyle(IOSTheme.bear)
                            .clipShape(Capsule())
                        }
                    }
                    .iosCard()
                }
            }
        }
    }

    // MARK: - Orders Section

    @ViewBuilder
    private var ordersSection: some View {
        HStack {
            IOSSectionLabel(text: "Pending Limit Orders")
            Spacer()
            Button("全部撤单") {
                confirmBatchAction = .cancelAll
            }
            .font(IOSTheme.mono)
            .foregroundStyle(IOSTheme.warning)
            .disabled(pendingOrdersCount == 0 || busy)
        }
        .padding(.horizontal, 2)

        if env.accountMode == .paper {
            let pendingPaper = paperPositions.filter { $0.status == "pending" }
            if pendingPaper.isEmpty {
                emptyCard("暂无模拟挂单", "在快捷下单中切换「限价挂单」即可提交条件委托。")
            } else {
                ForEach(pendingPaper) { order in
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 6) {
                                Text(order.symbol)
                                    .font(.system(size: 15, weight: .bold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.text)
                                ObsidianPill(
                                    text: order.side.uppercased(),
                                    color: order.side.lowercased() == "short" ? IOSTheme.bear : IOSTheme.bull
                                )
                            }
                            Text("限价 \(IOSTheme.formatPrice(order.entryPrice)) · 冻结 \(IOSTheme.formatUSD(order.sizeUsdt))")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .monospacedDigit()
                        }
                        Spacer()
                        Button("撤单") {
                            Task { await cancelPaperOrder(order.id) }
                        }
                        .font(.system(size: 12.5, weight: .bold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(IOSTheme.warning.opacity(0.18))
                        .foregroundStyle(IOSTheme.warning)
                        .clipShape(Capsule())
                    }
                    .iosCard(padding: 14)
                }
            }
        } else {
            let liveOrders = liveData?.orders ?? []
            if liveOrders.isEmpty {
                emptyCard("暂无未成交委托", "所有实盘/券商委托均已成交或撤销。")
            } else {
                ForEach(liveOrders) { order in
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 6) {
                                Text(order.symbol)
                                    .font(.system(size: 15, weight: .bold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.text)
                                ObsidianPill(text: "\(order.side.uppercased()) · \(order.type.uppercased())", color: IOSTheme.info)
                            }
                            Text("数量 \(String(format: "%.4g", order.quantity)) · 价格 \(order.price.map { IOSTheme.formatPrice($0) } ?? "市价")")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                                .monospacedDigit()
                        }
                        Spacer()
                        Button("撤单") {
                            Task { await cancelLiveOrder(order.id) }
                        }
                        .font(.system(size: 12.5, weight: .bold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(IOSTheme.warning.opacity(0.18))
                        .foregroundStyle(IOSTheme.warning)
                        .clipShape(Capsule())
                    }
                    .iosCard(padding: 14)
                }
            }
        }
    }

    // MARK: - Managed Strategy Deployments (Control Only, No DSL Editing)

    @ViewBuilder
    private var deploymentsSection: some View {
        if deployments.isEmpty {
            emptyCard("暂无托管自动策略", "策略规则 DSL 与可视化画布请在 Web 策略工坊编辑部署，部署后可在此实时监控与一键启停。")
        } else {
            ForEach(deployments) { dep in
                let isRunning = dep.status.lowercased() == "running"
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(dep.name)
                                .font(.system(size: 15, weight: .bold))
                                .foregroundStyle(IOSTheme.text)
                            Text("\(dep.symbols.joined(separator: ", ")) · \(dep.timeframe) · \(dep.brokerProvider.uppercased())")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                        Spacer()
                        ObsidianPill(
                            text: dep.status.uppercased(),
                            color: isRunning ? IOSTheme.bull : IOSTheme.warning
                        )
                    }

                    HStack(spacing: 8) {
                        Button {
                            Task { await controlDeployment(dep, action: isRunning ? "pause" : "resume") }
                        } label: {
                            Label(isRunning ? "暂停托管" : "恢复运行", systemImage: isRunning ? "pause.fill" : "play.fill")
                                .font(.system(size: 12.5, weight: .bold))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9)
                                .background((isRunning ? IOSTheme.warning : IOSTheme.bull).opacity(0.16))
                                .foregroundStyle(isRunning ? IOSTheme.warning : IOSTheme.bull)
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                        }

                        Button(role: .destructive) {
                            Task { await controlDeployment(dep, action: "stop") }
                        } label: {
                            Label("停止", systemImage: "stop.fill")
                                .font(.system(size: 12.5, weight: .bold))
                                .padding(.horizontal, 16)
                                .padding(.vertical, 9)
                                .background(IOSTheme.bear.opacity(0.14))
                                .foregroundStyle(IOSTheme.bear)
                                .clipShape(RoundedRectangle(cornerRadius: 9))
                        }
                    }
                }
                .iosCard()
            }
        }

        HStack(spacing: 10) {
            Image(systemName: "desktopcomputer")
                .foregroundStyle(IOSTheme.textMuted)
            Text("策略 DSL 编写、DAG 画布与多参数回测请在 Web 端（app.novspaceai.xyz）完成。")
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textMuted)
        }
        .iosCard(padding: 12)
    }

    private func emptyCard(_ title: String, _ subtitle: String) -> some View {
        VStack(spacing: 6) {
            Text(title).font(IOSTheme.sectionTitle).foregroundStyle(IOSTheme.text)
            Text(subtitle)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 22)
        .iosCard()
    }

    // MARK: - Counts & Actions

    private var openPositionsCount: Int {
        if env.accountMode == .paper {
            return paperPositions.filter { $0.status == "open" }.count
        }
        return liveData?.positions.count ?? 0
    }

    private var pendingOrdersCount: Int {
        if env.accountMode == .paper {
            return paperPositions.filter { $0.status == "pending" }.count
        }
        return liveData?.orders.count ?? 0
    }

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let accTask = try? api.getPaperAccount()
        async let posTask = try? api.getPaperPositions(refresh: true)
        async let liveTask = try? execAPI.getOrdersPositions()
        async let depTask = try? api.getDeployments()

        if let a = await accTask { paperAccount = a }
        if let p = await posTask { paperPositions = p }
        if let l = await liveTask { liveData = l }
        if let d = await depTask { deployments = d }
        isLoading = false
    }

    private func closePaper(_ pos: IOSPaperPositionItem) async {
        guard let sigId = pos.signalId else { return }
        busy = true
        do {
            try await api.closePaperPosition(signalId: sigId)
            toastMsg = "已平仓 \(pos.symbol)"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func closeLive(_ pos: PositionBFFResponse) async {
        if env.biometricLiveGate {
            if case .failure(let err) = await IOSBiometricGate.authenticate(reason: "验证身份以市价平仓 \(pos.symbol)") {
                errorMsg = err.localizedDescription
                return
            }
        }
        busy = true
        do {
            _ = try await execAPI.closePosition(id: pos.id)
            toastMsg = "已提交 \(pos.symbol) 市价平仓"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func cancelPaperOrder(_ orderId: String) async {
        busy = true
        do {
            try await api.cancelBrokerOrder(provider: "paper", orderId: orderId)
            toastMsg = "模拟挂单已撤销"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func cancelLiveOrder(_ orderId: String) async {
        busy = true
        do {
            _ = try await execAPI.cancelOrder(id: orderId)
            toastMsg = "委托已撤销"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func executeBatch(_ action: BatchAction) async {
        if env.accountMode == .live && env.biometricLiveGate {
            if case .failure(let err) = await IOSBiometricGate.authenticate(reason: action.title) {
                errorMsg = err.localizedDescription
                return
            }
        }
        busy = true
        do {
            if action == .cancelAll {
                if env.accountMode == .paper {
                    let pending = paperPositions.filter { $0.status == "pending" }
                    for item in pending {
                        try await api.cancelBrokerOrder(provider: "paper", orderId: item.id)
                    }
                    toastMsg = "已撤销 \(pending.count) 笔模拟挂单"
                } else {
                    let res = try await execAPI.cancelAllOrders()
                    toastMsg = "已撤销 \(res.affectedCount) 笔挂单"
                }
            } else {
                let res = try await execAPI.forceCloseAllPositions()
                toastMsg = "已平仓 \(res.affectedCount) 笔持仓"
            }
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }

    private func controlDeployment(_ dep: IOSMobileDeployment, action: String) async {
        busy = true
        do {
            try await api.controlDeployment(id: dep.id, action: action)
            toastMsg = "\(dep.name) 已执行 \(action)"
            await loadAll()
        } catch {
            errorMsg = error.localizedDescription
        }
        busy = false
    }
}

// MARK: - Quick Order Sheet with Inline R-Multiple Position Sizer

private struct IOSQuickOrderSheet: View {
    @Bindable var env: IOSAppEnvironment
    let initialDraft: IOSQuickOrderDraft?
    let accountEquity: Double
    let onSubmitted: (String) -> Void

    @Environment(\.dismiss) private var dismiss

    @State private var symbol = "BTC/USDT"
    @State private var side = "buy"
    @State private var orderType = "market"
    @State private var qtyText = "0.01"
    @State private var entryPriceText = ""
    @State private var stopLossText = ""
    @State private var takeProfitText = ""
    @State private var brokerProvider = "paper"

    @State private var showRSizer = false
    @State private var riskPct: Double = 1.0
    @State private var sizerResult: IOSPositionSizeResult?
    @State private var sizingBusy = false
    @State private var submitting = false
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    var body: some View {
        NavigationStack {
            Form {
                Section("交易标的与方向") {
                    TextField("标的（如 BTC/USDT、NVDA、0700.HK）", text: $symbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    Picker("方向", selection: $side) {
                        Text("做多 / 买入").tag("buy")
                        Text("做空 / 卖出").tag("sell")
                    }
                    .pickerStyle(.segmented)

                    Picker("订单类型", selection: $orderType) {
                        Text("市价单").tag("market")
                        Text("限价挂单").tag("limit")
                    }
                    .pickerStyle(.segmented)

                    if env.accountMode != .paper {
                        Picker("路由券商", selection: $brokerProvider) {
                            Text("模拟账本 (Paper)").tag("paper")
                            Text("OKX V5").tag("okx")
                            Text("Alpaca (美股)").tag("alpaca")
                            Text("Futu (港美股)").tag("futu")
                            Text("LongPort").tag("longport")
                        }
                    }
                }

                Section("数量与风控价位") {
                    if orderType == "limit" || showRSizer {
                        TextField(orderType == "limit" ? "限价（必填）" : "参考入场价（用于 R 计算）", text: $entryPriceText)
                            .keyboardType(.decimalPad)
                    }
                    TextField("下单数量（Qty）", text: $qtyText)
                        .keyboardType(.decimalPad)
                    TextField("止损价 SL（可选）", text: $stopLossText)
                        .keyboardType(.decimalPad)
                    TextField("止盈价 TP（可选）", text: $takeProfitText)
                        .keyboardType(.decimalPad)
                }

                Section {
                    DisclosureGroup("R-Multiple 仓位计算器", isExpanded: $showRSizer) {
                        VStack(alignment: .leading, spacing: 10) {
                            HStack {
                                Text("单笔风险比例")
                                Spacer()
                                Text(String(format: "%.1f%%（约 %@）", riskPct, IOSTheme.formatUSD(accountEquity * riskPct / 100)))
                                    .font(IOSTheme.mono)
                                    .foregroundStyle(IOSTheme.accent)
                                    .monospacedDigit()
                            }
                            Slider(value: $riskPct, in: 0.2...5.0, step: 0.2)
                                .tint(IOSTheme.accent)

                            Button {
                                Task { await computeRSize() }
                            } label: {
                                HStack {
                                    if sizingBusy { ProgressView() }
                                    Text("自动计算建议手数并回填")
                                }
                                .frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.borderedProminent)
                            .tint(IOSTheme.accent)
                            .disabled(sizingBusy || Double(entryPriceText) == nil || Double(stopLossText) == nil)

                            if let res = sizerResult {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text("建议数量：\(String(format: "%.6g", res.recommendedQty)) · 名义 \(IOSTheme.formatUSD(res.notionalValue))")
                                        .font(IOSTheme.mono)
                                        .foregroundStyle(IOSTheme.bull)
                                    if let rr = res.rewardRiskRatio {
                                        Text(String(format: "盈亏比 R:R = %.2f · %@", rr, res.lotRule))
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textSecondary)
                                    }
                                    ForEach(res.warnings, id: \.self) { warn in
                                        Text("⚠︎ \(warn)")
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.warning)
                                    }
                                }
                                .padding(.top, 4)
                            }
                        }
                    }
                }

                if let errorMsg {
                    Section {
                        Text(errorMsg).font(IOSTheme.mono).foregroundStyle(IOSTheme.bear)
                    }
                }

                Section {
                    Button {
                        Task { await submitOrder() }
                    } label: {
                        HStack {
                            Spacer()
                            if submitting { ProgressView().tint(IOSTheme.onAccent) }
                            Text(submitTitle)
                                .font(.system(size: 16, weight: .bold))
                            Spacer()
                        }
                        .padding(.vertical, 6)
                    }
                    .listRowBackground(side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                    .foregroundStyle(IOSTheme.onAccent)
                    .disabled(submitting || Double(qtyText) == nil || symbol.isEmpty)
                }
            }
            .navigationTitle("快捷下单 · \(env.accountMode.shortLabel)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
            }
            .onAppear {
                brokerProvider = env.accountMode == .paper ? "paper" : "okx"
                if let draft = initialDraft {
                    symbol = draft.symbol
                    side = draft.side
                    if let sl = draft.stopLoss { stopLossText = String(sl) }
                    if let tp = draft.takeProfit { takeProfitText = String(tp) }
                }
            }
        }
    }

    private var submitTitle: String {
        let dir = side == "buy" ? "做多" : "做空"
        let prefix = env.accountMode == .live && brokerProvider != "paper" ? "Face ID · 实盘" : "确认"
        return "\(prefix)\(dir) \(symbol)"
    }

    private func computeRSize() async {
        guard let entry = Double(entryPriceText), let sl = Double(stopLossText) else { return }
        sizingBusy = true
        errorMsg = nil
        do {
            let res = try await api.computePositionSize(
                symbol: symbol,
                side: side,
                entryPrice: entry,
                stopLoss: sl,
                takeProfit: Double(takeProfitText),
                accountEquity: max(accountEquity, 1000),
                riskPct: riskPct
            )
            sizerResult = res
            if res.recommendedQty > 0 {
                qtyText = String(format: "%.6g", res.recommendedQty)
            }
        } catch {
            errorMsg = error.localizedDescription
        }
        sizingBusy = false
    }

    private func submitOrder() async {
        guard let qty = Double(qtyText), qty > 0 else { return }
        let targetProvider = env.accountMode == .paper ? "paper" : brokerProvider
        if env.accountMode == .live && targetProvider != "paper" && env.biometricLiveGate {
            if case .failure(let err) = await IOSBiometricGate.authenticate(reason: "验证 Face ID 以提交实盘订单 \(symbol)") {
                errorMsg = err.localizedDescription
                return
            }
        }
        submitting = true
        errorMsg = nil
        do {
            let res = try await api.submitBrokerOrder(
                symbol: symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased(),
                side: side,
                qty: qty,
                orderType: orderType,
                limitPrice: orderType == "limit" ? Double(entryPriceText) : nil,
                stopLoss: Double(stopLossText),
                takeProfit: Double(takeProfitText),
                providerName: targetProvider
            )
            onSubmitted("订单已提交（\(res.status ?? "ok") · \(targetProvider.uppercased())）")
            dismiss()
        } catch {
            errorMsg = error.localizedDescription
        }
        submitting = false
    }
}

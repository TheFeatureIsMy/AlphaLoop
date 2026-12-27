import SwiftUI

private struct IOSDeploymentsResponse: Decodable {
    let deployments: [IOSDeploymentItem]
}

private struct IOSDeploymentItem: Decodable, Identifiable {
    let id: Int
    let name: String
    let symbols: [String]
    let timeframe: String
    let brokerProvider: String
    let status: String
    let totalOrders: Int

    enum CodingKeys: String, CodingKey {
        case id, name, symbols, timeframe, status
        case brokerProvider = "broker_provider"
        case totalOrders = "total_orders"
    }
}

private struct IOSBrokerOrderResp: Decodable {
    let orderId: String?
    let status: String?

    enum CodingKeys: String, CodingKey {
        case status
        case orderId = "order_id"
    }
}

struct IOSExecutionView: View {
    let client: LiveNetworkClient

    @State private var data: OrdersPositionsBFFResponse?
    @State private var deployments: [IOSDeploymentItem] = []
    @State private var isLoading = false
    @State private var error: String?
    @State private var pending: PendingAction?
    @State private var batch: BatchKind?
    @State private var busy = false
    @State private var showQuickOrder = false
    @State private var orderSymbol = "BTC/USDT"
    @State private var orderSide = "buy"
    @State private var orderQty = "0.01"
    @State private var orderProvider = "paper"
    @State private var orderMsg: String?

    enum BatchKind: String, Identifiable {
        case cancelAll, closeAll
        var id: String { rawValue }
        var title: String {
            switch self {
            case .cancelAll: return "撤销全部挂单？"
            case .closeAll: return "市价平掉全部持仓？"
            }
        }
    }

    private var api: APIExecutionBFF { APIExecutionBFF(client: client) }

    enum PendingAction: Identifiable {
        case cancel(OrderBFFResponse)
        case close(PositionBFFResponse)

        var id: String {
            switch self {
            case .cancel(let order): return "cancel-\(order.id)"
            case .close(let position): return "close-\(position.id)"
            }
        }

        var title: String {
            switch self {
            case .cancel(let order): return "撤销 \(order.symbol) \(order.side) 订单？"
            case .close(let position): return "市价平掉 \(position.symbol) 仓位？"
            }
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        headerRow

                        if let data {
                            if data.state != "healthy" {
                                VStack(alignment: .leading, spacing: 6) {
                                    Label(data.state.uppercased(), systemImage: "exclamationmark.triangle.fill")
                                        .font(IOSTheme.mono)
                                        .foregroundStyle(IOSTheme.warning)
                                    if !data.reasonCodes.isEmpty {
                                        Text(data.reasonCodes.joined(separator: " · "))
                                            .font(IOSTheme.monoLabel)
                                            .foregroundStyle(IOSTheme.textSecondary)
                                    }
                                }
                                .iosCard(accentBorder: IOSTheme.warning.opacity(0.45))
                            }

                            batchControlCard(data)
                            if !deployments.isEmpty {
                                deploymentsCard
                            }
                            ordersCard(data)
                            positionsCard(data)
                        } else if !isLoading {
                            VStack(spacing: 8) {
                                Text("等待执行数据同步")
                                    .font(IOSTheme.mono)
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                            .iosCard()
                        }

                        if let error {
                            Text(error)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.4))
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 10)
                    .padding(.bottom, 100)
                }
                .refreshable { await load() }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task { await load() }
            .overlay {
                if isLoading && data == nil { ProgressView("加载中…").tint(IOSTheme.accent) }
            }
            .overlay {
                if busy { ProgressView().padding().background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12)) }
            }
            .confirmationDialog(
                pending?.title ?? "",
                isPresented: Binding(
                    get: { pending != nil },
                    set: { if !$0 { pending = nil } }
                ),
                titleVisibility: .visible
            ) {
                Button("确认", role: .destructive) {
                    Task { await confirm() }
                }
                Button("取消", role: .cancel) { pending = nil }
            } message: {
                Text("该操作会直接发送到执行端。")
            }
            .confirmationDialog(
                batch?.title ?? "",
                isPresented: Binding(
                    get: { batch != nil },
                    set: { if !$0 { batch = nil } }
                ),
                titleVisibility: .visible
            ) {
                Button("确认", role: .destructive) {
                    Task { await confirmBatch() }
                }
                Button("取消", role: .cancel) { batch = nil }
            } message: {
                Text("批量操作不可逐笔回滚。")
            }
        }
    }

    private var headerRow: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 4) {
                IOSSectionLabel(text: "Execution Floor")
                Text("执行")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            if let data {
                ObsidianPill(
                    text: "\(data.positions.count) 持仓 · \(data.orders.count) 挂单",
                    color: data.positions.isEmpty ? IOSTheme.textSecondary : IOSTheme.bull
                )
            }
            Button {
                showQuickOrder.toggle()
            } label: {
                Image(systemName: "plus.circle.fill")
                    .font(.system(size: 20))
                    .foregroundStyle(IOSTheme.accent)
            }
        }
        .sheet(isPresented: $showQuickOrder) {
            quickOrderSheet
        }
    }

    private var deploymentsCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            IOSSectionLabel(text: "统一自动托管策略 (\(deployments.count))")
            ForEach(deployments) { dep in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(dep.name)
                            .font(.system(size: 13.5, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                        Text("\(dep.brokerProvider.uppercased()) · \(dep.symbols.joined(separator: ", ")) · \(dep.timeframe)")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    Spacer()
                    ObsidianPill(
                        text: dep.status.uppercased(),
                        color: dep.status == "active" ? IOSTheme.bull : IOSTheme.warning
                    )
                }
                .padding(10)
                .background(IOSTheme.surface)
                .clipShape(RoundedRectangle(cornerRadius: 8))
            }
        }
        .iosCard()
    }

    private var quickOrderSheet: some View {
        NavigationStack {
            Form {
                Section("快捷委托 (统一 OMS)") {
                    TextField("标的 (如 BTC/USDT, NVDA)", text: $orderSymbol)
                        .textInputAutocapitalization(.characters)
                    Picker("方向", selection: $orderSide) {
                        Text("买入 / 做多").tag("buy")
                        Text("卖出 / 做空").tag("sell")
                    }
                    .pickerStyle(.segmented)
                    TextField("数量", text: $orderQty)
                        .keyboardType(.decimalPad)
                    Picker("执行通道", selection: $orderProvider) {
                        Text("Paper 统一模拟").tag("paper")
                        Text("OKX V5").tag("okx")
                        Text("Alpaca 美股").tag("alpaca")
                        Text("富途港美股").tag("futu")
                    }
                }
                if let orderMsg {
                    Section {
                        Text(orderMsg).font(IOSTheme.mono).foregroundStyle(IOSTheme.accent)
                    }
                }
            }
            .navigationTitle("快捷风控下单")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { showQuickOrder = false }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("提交") {
                        Task { await submitQuickOrder() }
                    }
                    .disabled(busy)
                }
            }
        }
    }

    private func submitQuickOrder() async {
        guard let qty = Double(orderQty), qty > 0 else {
            orderMsg = "请输入有效数量"
            return
        }
        busy = true
        orderMsg = nil
        do {
            struct QuickOrderBody: Encodable {
                let symbol: String
                let side: String
                let qty: Double
                let order_type: String
                let provider_name: String
            }
            let resp: IOSBrokerOrderResp = try await client.post(
                "/api/v2/brokers/orders",
                body: QuickOrderBody(
                    symbol: orderSymbol.trimmingCharacters(in: .whitespaces).uppercased(),
                    side: orderSide,
                    qty: qty,
                    order_type: "market",
                    provider_name: orderProvider
                )
            )
            orderMsg = "已提交 #\(resp.orderId ?? "ok") (\(resp.status ?? "ok"))"
            await load()
        } catch {
            orderMsg = "下单失败：\(error.localizedDescription)"
        }
        busy = false
    }

    private func batchControlCard(_ data: OrdersPositionsBFFResponse) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            IOSSectionLabel(text: "批量控制")
            HStack(spacing: 10) {
                Button {
                    batch = .cancelAll
                } label: {
                    Text("全部撤单")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(IOSTheme.surface)
                        .foregroundStyle(data.orders.isEmpty ? IOSTheme.textMuted : IOSTheme.accent)
                        .overlay(RoundedRectangle(cornerRadius: 9).stroke(IOSTheme.border, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .disabled(data.orders.isEmpty || busy)

                Button {
                    batch = .closeAll
                } label: {
                    Text("全部平仓")
                        .font(.system(size: 13, weight: .bold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                        .background(IOSTheme.bear.opacity(data.positions.isEmpty ? 0.08 : 0.18))
                        .foregroundStyle(data.positions.isEmpty ? IOSTheme.textMuted : IOSTheme.bear)
                        .overlay(RoundedRectangle(cornerRadius: 9).stroke(IOSTheme.bear.opacity(0.35), lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .disabled(data.positions.isEmpty || busy)
            }
        }
        .iosCard()
    }

    private func ordersCard(_ data: OrdersPositionsBFFResponse) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                IOSSectionLabel(text: "挂单 (\(data.orders.count))")
                Spacer()
            }
            if data.orders.isEmpty {
                Text("无挂单").font(IOSTheme.mono).foregroundStyle(IOSTheme.textSecondary)
            } else {
                ForEach(data.orders) { order in
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(order.symbol).font(.system(size: 13, weight: .bold, design: .monospaced)).foregroundStyle(IOSTheme.text)
                            Text("\(order.side) · \(order.type) · \(order.status)")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                        Spacer()
                        if let price = order.price {
                            Text(price, format: .number.precision(.fractionLength(2)))
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.text)
                        }
                        Button("撤单", role: .destructive) {
                            pending = .cancel(order)
                        }
                        .font(IOSTheme.monoLabel)
                        .padding(.horizontal, 10).padding(.vertical, 6)
                        .background(IOSTheme.bear.opacity(0.14))
                        .foregroundStyle(IOSTheme.bear)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                    }
                    .padding(11)
                    .background(IOSTheme.surface)
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(IOSTheme.border, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }
        }
        .iosCard()
    }

    private func positionsCard(_ data: OrdersPositionsBFFResponse) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            IOSSectionLabel(text: "持仓 (\(data.positions.count))")
            if data.positions.isEmpty {
                Text("无持仓").font(IOSTheme.mono).foregroundStyle(IOSTheme.textSecondary)
            } else {
                ForEach(data.positions) { position in
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text(position.symbol).font(.system(size: 14, weight: .bold, design: .monospaced)).foregroundStyle(IOSTheme.text)
                            ObsidianPill(text: position.side.uppercased(), color: position.side.lowercased() == "long" ? IOSTheme.bull : IOSTheme.bear)
                            Spacer()
                            Text(position.unrealizedPnlPct, format: .number.precision(.fractionLength(2)))
                                .font(.system(size: 13, weight: .bold, design: .monospaced))
                                .foregroundStyle(position.unrealizedPnl >= 0 ? IOSTheme.bull : IOSTheme.bear)
                        }
                        HStack {
                            Text("入场 \(position.avgEntryPrice, format: .number.precision(.fractionLength(2)))")
                            Text("现价 \(position.currentPrice, format: .number.precision(.fractionLength(2)))")
                            Spacer()
                            Button("平仓", role: .destructive) {
                                pending = .close(position)
                            }
                            .font(IOSTheme.monoLabel)
                            .padding(.horizontal, 10).padding(.vertical, 5)
                            .background(IOSTheme.bear.opacity(0.14))
                            .foregroundStyle(IOSTheme.bear)
                            .clipShape(RoundedRectangle(cornerRadius: 6))
                        }
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                    }
                    .padding(12)
                    .background(IOSTheme.surface)
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(IOSTheme.border, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }
        }
        .iosCard()
    }

    private func load() async {
        isLoading = true
        error = nil
        do {
            data = try await api.getOrdersPositions()
            if let depResp: IOSDeploymentsResponse = try? await client.get("/api/v2/execution/deployments") {
                deployments = depResp.deployments
            }
        } catch {
            self.error = error.localizedDescription
        }
        isLoading = false
    }

    private func confirmBatch() async {
        guard let kind = batch else { return }
        batch = nil
        busy = true
        error = nil
        do {
            switch kind {
            case .cancelAll:
                _ = try await api.cancelAllOrders()
            case .closeAll:
                _ = try await api.forceCloseAllPositions()
            }
            await load()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }

    private func confirm() async {
        guard let action = pending else { return }
        pending = nil
        busy = true
        error = nil
        do {
            switch action {
            case .cancel(let order):
                _ = try await api.cancelOrder(id: order.id)
            case .close(let position):
                _ = try await api.closePosition(id: position.id)
            }
            await load()
        } catch {
            self.error = error.localizedDescription
        }
        busy = false
    }
}

import SwiftUI

struct IOSSignalDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: SignalDetailViewModel
    @State private var debouncer = IOSDebouncer()
    @State private var showArchiveDialog = false

    init(env: IOSAppEnvironment, signalId: String) {
        self.env = env
        _vm = State(initialValue: SignalDetailViewModel(env: env, signalId: signalId))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                banners

                if let signal = vm.signal {
                    headerCard(signal)
                    actionCard(signal)
                    priceLevelsCard(signal)
                    thesisCard(signal)
                    if let reasoning = signal.reasoning, !reasoning.isEmpty {
                        textSection(title: L10n.IOS.signalReasoning, body: reasoning)
                    }
                    if let trigger = signal.triggerCondition, !trigger.isEmpty {
                        dictionarySection(title: L10n.IOS.triggerCondition, dict: trigger)
                    }
                    if let state = signal.currentState, !state.isEmpty {
                        dictionarySection(title: L10n.IOS.currentState, dict: state)
                    }
                    if !signal.evidence.isEmpty {
                        evidenceSection(signal.evidence)
                    }
                    if !signal.lifecycleEvents.isEmpty {
                        lifecycleSection(signal.lifecycleEvents)
                    }
                } else if vm.isInitialLoading {
                    IOSSkeletonRows(count: 4)
                } else {
                    IOSEmptyStateView(
                        title: L10n.IOS.signalDetail,
                        message: L10n.zh("未找到该信号，可能已过期或被清理。", en: "Signal not found; it may have expired or been removed."),
                        systemImage: "doc.questionmark"
                    )
                    .iosCard()
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .iosPageBackground()
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.signalDetail)
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.realtimeSocket.signalRevision) {
            debouncer.schedule(after: 900) {
                await vm.refresh(force: false)
            }
        }
        .confirmationDialog(
            L10n.IOS.archive,
            isPresented: $showArchiveDialog,
            titleVisibility: .visible
        ) {
            Button(L10n.IOS.archive, role: .destructive) {
                Task {
                    let ok = await vm.archive()
                    if ok {
                        IOSHaptics.orderSuccess()
                        env.showToast(L10n.IOS.archive)
                        env.popLast()
                    } else {
                        IOSHaptics.warning()
                    }
                }
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            Text(L10n.zh("归档后信号将从活跃列表移除。", en: "Archiving removes this signal from active lists."))
        }
    }

    @ViewBuilder
    private var banners: some View {
        if let actionError = vm.actionError, !actionError.isEmpty {
            IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let status = vm.statusMessage, !status.isEmpty {
            IOSStatusBanner(message: status, kind: .success, onDismiss: { vm.statusMessage = nil })
        }
        if let loadError = vm.loadError, vm.signal == nil {
            IOSStatusBanner(
                message: loadError,
                kind: .error,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
        if let sectionError = vm.sectionErrors["detail"], vm.signal != nil {
            IOSStatusBanner(
                message: "\(sectionError) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
    }

    private func headerCard(_ signal: IOSSignalItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.xs) {
                Text(signal.symbol)
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                IOSBadge(
                    text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                    color: signal.isShort ? env.gainDownColor : env.gainUpColor
                )
                Spacer()
                IOSBadge(text: signal.status.uppercased(), color: IOSTheme.info)
            }

            HStack(spacing: IOSSpacing.md) {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(L10n.IOS.confidence)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                    Text("\(signal.confidencePct)%")
                        .font(IOSTheme.monoMetric)
                        .foregroundStyle(IOSTheme.text)
                        .monospacedDigit()
                }
                if let score = signal.score {
                    VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                        Text("Score")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                        Text(String(format: "%.1f", score))
                            .font(IOSTheme.monoMetric)
                            .foregroundStyle(IOSTheme.accent)
                            .monospacedDigit()
                    }
                }
                Spacer()
                if let risk = signal.riskLevel, !risk.isEmpty {
                    VStack(alignment: .trailing, spacing: IOSSpacing.xxs) {
                        Text(L10n.IOS.riskLevel)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                        IOSBadge(text: risk.uppercased(), color: IOSTheme.warning)
                    }
                }
            }

            HStack {
                if let source = signal.sourceType, !source.isEmpty {
                    Text(source)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                if let tf = signal.timeframe, !tf.isEmpty {
                    Text("· \(tf)")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                if let created = signal.createdAt {
                    Text(created)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                        .lineLimit(1)
                }
            }
        }
        .iosCard()
    }

    private func actionCard(_ signal: IOSSignalItem) -> some View {
        VStack(spacing: IOSSpacing.sm) {
            Button {
                if let draft = vm.followDraft() {
                    env.present(.follow(draft))
                } else {
                    env.openQuickFollow(
                        symbol: signal.symbol,
                        side: signal.isShort ? "sell" : "buy",
                        referencePrice: signal.entryPrice,
                        stopLoss: signal.stopLoss,
                        takeProfit: signal.takeProfit
                    )
                }
            } label: {
                HStack {
                    if vm.isActionBusy { ProgressView().tint(IOSTheme.onAccent) }
                    Text(L10n.IOS.follow)
                }
            }
            .buttonStyle(.iosPrimary)
            .disabled(vm.isActionBusy)

            HStack(spacing: IOSSpacing.xs) {
                Button {
                    Task {
                        if await vm.observePaper() {
                            env.portfolioRevision += 1
                            env.showToast(L10n.zh("已加入模拟观察仓", en: "Added to paper watch"))
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                } label: {
                    Text(L10n.IOS.observePaper)
                }
                .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
                .disabled(vm.isActionBusy)

                Button {
                    Task {
                        if await vm.pushTicket(), let msg = vm.statusMessage {
                            env.showToast(msg)
                        } else if !vm.isActionBusy {
                            IOSHaptics.warning()
                        }
                    }
                } label: {
                    Text(L10n.IOS.pushTicket)
                }
                .buttonStyle(.iosSecondary)
                .disabled(vm.isActionBusy)

                Button {
                    showArchiveDialog = true
                } label: {
                    Text(L10n.IOS.archive)
                }
                .buttonStyle(.iosDestructive)
                .disabled(vm.isActionBusy)
            }
        }
        .iosCard()
    }

    private func priceLevelsCard(_ signal: IOSSignalItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: "\(L10n.IOS.price) / SL / TP")
            LazyVGrid(
                columns: [GridItem(.flexible(), spacing: IOSSpacing.xs), GridItem(.flexible(), spacing: IOSSpacing.xs), GridItem(.flexible(), spacing: IOSSpacing.xs)],
                spacing: IOSSpacing.xs
            ) {
                MetricTile(label: L10n.IOS.entryPrice, value: signal.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")
                MetricTile(label: L10n.IOS.stopLoss, value: signal.stopLoss.map { IOSTheme.formatPrice($0) } ?? "—", valueColor: signal.stopLoss != nil ? IOSTheme.riskDanger : IOSTheme.text)
                MetricTile(label: L10n.IOS.takeProfit, value: signal.takeProfit.map { IOSTheme.formatPrice($0) } ?? "—", valueColor: signal.takeProfit != nil ? env.gainUpColor : IOSTheme.text)
            }
        }
        .iosCard()
    }

    private func thesisCard(_ signal: IOSSignalItem) -> some View {
        textSection(title: L10n.IOS.signalThesis, body: signal.displayThesis)
    }

    private func textSection(title: String, body: String) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: title)
            Text(body)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .iosCard()
    }

    private func dictionarySection(title: String, dict: [String: AnyCodable]) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: title)
            ForEach(Array(dict.keys.sorted()), id: \.self) { key in
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    Text(key)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.accent)
                    Text(formatAny(dict[key]?.value))
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.text)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if key != dict.keys.sorted().last {
                    IOSHairlineDivider()
                }
            }
        }
        .iosCard()
    }

    private func evidenceSection(_ items: [IOSSignalEvidence]) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: "\(L10n.IOS.evidence) (\(items.count))")
            ForEach(items) { item in
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    HStack {
                        IOSBadge(text: item.evidenceType, color: IOSTheme.accent)
                        Spacer()
                        if let q = item.qualityScore {
                            Text(String(format: "%.2f", q))
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    }
                    Text(item.detail)
                        .font(IOSTheme.bodyText)
                        .foregroundStyle(IOSTheme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if let ref = item.evidenceRef, !ref.isEmpty {
                        Text(ref)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                }
                .padding(IOSSpacing.sm)
                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            }
        }
        .iosCard()
    }

    private func lifecycleSection(_ events: [IOSSignalLifecycleEvent]) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.lifecycle)
            ForEach(events) { item in
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    HStack {
                        Text(item.eventType)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        Spacer()
                        if let t = item.createdAt {
                            Text(t)
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    if item.fromStatus != nil || item.toStatus != nil {
                        Text("\(item.fromStatus ?? "—") → \(item.toStatus ?? "—")")
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.accent)
                    }
                    if let reason = item.reason, !reason.isEmpty {
                        Text(reason)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .iosCard()
    }

    private func formatAny(_ value: Any?) -> String {
        guard let value else { return "—" }
        if let b = value as? Bool { return b ? "true" : "false" }
        if let s = value as? String { return s }
        if let n = value as? NSNumber { return n.stringValue }
        if let arr = value as? [Any] {
            return arr.map { formatAny($0) }.joined(separator: ", ")
        }
        if let dict = value as? [String: Any] {
            return dict.keys.sorted().map { "\($0): \(formatAny(dict[$0]))" }.joined(separator: ", ")
        }
        return String(describing: value)
    }
}

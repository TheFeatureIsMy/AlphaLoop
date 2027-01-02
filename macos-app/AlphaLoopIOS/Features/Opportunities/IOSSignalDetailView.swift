import SwiftUI

struct IOSSignalDetailView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: SignalDetailViewModel
    @State private var debouncer = IOSDebouncer()
    @State private var showArchiveDialog = false
    @State private var showTechDetails = false

    init(env: IOSAppEnvironment, signalId: String) {
        self.env = env
        _vm = State(initialValue: SignalDetailViewModel(env: env, signalId: signalId))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                banners

                if let signal = vm.signal {
                    heroHeader(signal)
                    priceLevelsCard(signal)
                    thesisCard(signal)
                    if let reasoning = signal.reasoning, !reasoning.isEmpty {
                        editorialCard(title: L10n.IOS.signalReasoning, body: reasoning)
                    }
                    if !signal.evidence.isEmpty {
                        evidenceSection(signal.evidence)
                    }
                    if !signal.lifecycleEvents.isEmpty {
                        lifecycleSection(signal.lifecycleEvents)
                    }
                    if hasTechnicalPayload(signal) {
                        technicalPayloadDisclosure(signal)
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
        .safeAreaInset(edge: .bottom) {
            if let signal = vm.signal {
                stickyActionDock(signal)
            }
        }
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

    // MARK: - Banners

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

    // MARK: - Borderless Hero Header

    private func heroHeader(_ signal: IOSSignalItem) -> some View {
        let dirColor = signal.isShort ? env.gainDownColor : env.gainUpColor

        return VStack(alignment: .leading, spacing: IOSSpacing.md) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: signal.symbol, size: 42)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Text(signal.symbol)
                            .font(.system(size: 20, weight: .bold))
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(
                            text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                            color: dirColor
                        )
                    }
                    HStack(spacing: 6) {
                        if let source = signal.sourceType, !source.isEmpty {
                            Text(source)
                        }
                        if let tf = signal.timeframe, !tf.isEmpty {
                            Text("· \(tf)")
                        }
                        if let created = signal.createdAt, !created.isEmpty {
                            Text("· \(created)")
                                .lineLimit(1)
                        }
                    }
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
                }

                Spacer()
                IOSBadge(text: signal.status.uppercased(), color: IOSTheme.info)
            }

            // Clean 3-stat horizontal Bento strip
            HStack(spacing: 0) {
                heroStat(
                    label: L10n.IOS.confidence,
                    value: "\(signal.confidencePct)%",
                    tint: signal.confidencePct >= 75 ? env.gainUpColor : IOSTheme.text
                )
                Divider()
                    .frame(height: 28)
                    .overlay(IOSTheme.hairline)
                heroStat(
                    label: L10n.zh("量化评分", en: "Score"),
                    value: signal.score.map { String(format: "%.1f", $0) } ?? "—",
                    tint: IOSTheme.accent
                )
                Divider()
                    .frame(height: 28)
                    .overlay(IOSTheme.hairline)
                heroStat(
                    label: L10n.IOS.riskLevel,
                    value: signal.riskLevel?.uppercased() ?? "—",
                    tint: riskTint(signal.riskLevel)
                )
            }
            .padding(.vertical, 12)
            .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
                    .stroke(IOSTheme.hairline, lineWidth: 0.5)
            )
        }
    }

    private func heroStat(label: String, value: String, tint: Color) -> some View {
        VStack(spacing: 3) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(.system(size: 16, weight: .bold, design: .monospaced))
                .monospacedDigit()
                .foregroundStyle(tint)
        }
        .frame(maxWidth: .infinity)
    }

    private func riskTint(_ risk: String?) -> Color {
        switch risk?.lowercased() {
        case "high", "extreme", "danger": return IOSTheme.riskDanger
        case "medium", "moderate": return IOSTheme.warning
        case "low": return env.gainUpColor
        default: return IOSTheme.textSecondary
        }
    }

    // MARK: - Price Levels & Visual Risk/Reward Bar

    private func priceLevelsCard(_ signal: IOSSignalItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.zh("入场与风控价位", en: "Entry & Protection Levels"))

            if let entry = signal.entryPrice, entry > 0, signal.stopLoss != nil, signal.takeProfit != nil {
                IOSRiskRewardBar(
                    entry: entry,
                    stopLoss: signal.stopLoss,
                    takeProfit: signal.takeProfit,
                    upColor: env.gainUpColor
                )
                IOSHairlineDivider()
            }

            HStack(spacing: IOSSpacing.sm) {
                levelColumn(
                    label: L10n.IOS.entryPrice,
                    value: signal.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—",
                    tint: IOSTheme.text
                )
                Spacer()
                levelColumn(
                    label: L10n.IOS.stopLoss,
                    value: signal.stopLoss.map { IOSTheme.formatPrice($0) } ?? "—",
                    tint: signal.stopLoss != nil ? IOSTheme.riskDanger : IOSTheme.textMuted,
                    alignment: .center
                )
                Spacer()
                levelColumn(
                    label: L10n.IOS.takeProfit,
                    value: signal.takeProfit.map { IOSTheme.formatPrice($0) } ?? "—",
                    tint: signal.takeProfit != nil ? env.gainUpColor : IOSTheme.textMuted,
                    alignment: .trailing
                )
            }
        }
        .iosCard()
    }

    private func levelColumn(
        label: String,
        value: String,
        tint: Color,
        alignment: HorizontalAlignment = .leading
    ) -> some View {
        VStack(alignment: alignment, spacing: 3) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(IOSTheme.mono)
                .monospacedDigit()
                .foregroundStyle(tint)
        }
    }

    // MARK: - Editorial Thesis & Reasoning

    private func thesisCard(_ signal: IOSSignalItem) -> some View {
        editorialCard(title: L10n.IOS.signalThesis, body: signal.displayThesis)
    }

    private func editorialCard(title: String, body: String) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: title)
            Text(body)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .iosCard()
    }

    // MARK: - Evidence

    private func evidenceSection(_ items: [IOSSignalEvidence]) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: "\(L10n.IOS.evidence) (\(items.count))")
            VStack(spacing: 0) {
                ForEach(Array(items.enumerated()), id: \.element.id) { idx, item in
                    VStack(alignment: .leading, spacing: 6) {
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
                            .lineSpacing(3)
                            .fixedSize(horizontal: false, vertical: true)
                        if let ref = item.evidenceRef, !ref.isEmpty {
                            Text(ref)
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    .padding(.vertical, 10)

                    if idx < items.count - 1 {
                        IOSHairlineDivider()
                    }
                }
            }
        }
        .iosCard()
    }

    // MARK: - Lifecycle Timeline

    private func lifecycleSection(_ events: [IOSSignalLifecycleEvent]) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.lifecycle)
            VStack(alignment: .leading, spacing: 12) {
                ForEach(events) { item in
                    HStack(alignment: .top, spacing: 10) {
                        Circle()
                            .fill(IOSTheme.accent)
                            .frame(width: 7, height: 7)
                            .padding(.top, 5)
                        VStack(alignment: .leading, spacing: 3) {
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
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(IOSTheme.accent)
                            }
                            if let reason = item.reason, !reason.isEmpty {
                                Text(reason)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                        }
                    }
                }
            }
        }
        .iosCard()
    }

    // MARK: - Collapsible Technical Payload (Avoids Raw Key/Value Wall)

    private func hasTechnicalPayload(_ signal: IOSSignalItem) -> Bool {
        let hasTrigger = !(signal.triggerCondition ?? [:]).isEmpty
        let hasState = !(signal.currentState ?? [:]).isEmpty
        return hasTrigger || hasState
    }

    private func technicalPayloadDisclosure(_ signal: IOSSignalItem) -> some View {
        DisclosureGroup(isExpanded: $showTechDetails) {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                if let trigger = signal.triggerCondition, !trigger.isEmpty {
                    dictionaryBlock(title: L10n.IOS.triggerCondition, dict: trigger)
                }
                if let state = signal.currentState, !state.isEmpty {
                    dictionaryBlock(title: L10n.IOS.currentState, dict: state)
                }
            }
            .padding(.top, IOSSpacing.sm)
        } label: {
            HStack(spacing: 8) {
                Image(systemName: "slider.horizontal.3")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(IOSTheme.textSecondary)
                Text(L10n.zh("技术指标与触发状态", en: "Technical Trigger & State"))
                    .font(IOSTheme.bodyStrong)
                    .foregroundStyle(IOSTheme.text)
            }
        }
        .tint(IOSTheme.textSecondary)
        .iosCard()
    }

    private func dictionaryBlock(title: String, dict: [String: AnyCodable]) -> some View {
        let keys = dict.keys.sorted()
        return VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(IOSTheme.monoLabel)
                .foregroundStyle(IOSTheme.textMuted)
            ForEach(keys, id: \.self) { key in
                HStack(alignment: .top, spacing: 10) {
                    Text(key)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.accent)
                    Spacer(minLength: 8)
                    Text(formatAny(dict[key]?.value))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.text)
                        .multilineTextAlignment(.trailing)
                        .textSelection(.enabled)
                }
                if key != keys.last {
                    IOSHairlineDivider()
                }
            }
        }
    }

    // MARK: - Sticky Frosted Action Dock

    private func stickyActionDock(_ signal: IOSSignalItem) -> some View {
        VStack(spacing: IOSSpacing.xs) {
            Button {
                IOSHaptics.selection()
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
                HStack(spacing: 8) {
                    if vm.isActionBusy {
                        ProgressView().tint(IOSTheme.onAccent)
                    } else {
                        Image(systemName: "bolt.fill")
                            .font(.system(size: 14, weight: .bold))
                    }
                    Text(L10n.IOS.follow)
                        .font(.system(size: 15, weight: .semibold))
                }
                .frame(maxWidth: .infinity, minHeight: 48)
                .foregroundStyle(IOSTheme.onAccent)
                .background(
                    LinearGradient(
                        colors: [env.accountMode.accentColor, env.accountMode.accentColor.opacity(0.84)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                )
            }
            .buttonStyle(.iosCardPress)
            .disabled(vm.isActionBusy)

            HStack(spacing: IOSSpacing.xs) {
                secondaryDockButton(
                    icon: "eye",
                    title: L10n.IOS.observePaper,
                    tint: IOSTheme.paperAccent
                ) {
                    Task {
                        if await vm.observePaper() {
                            env.portfolioRevision += 1
                            env.showToast(L10n.zh("已加入模拟观察仓", en: "Added to paper watch"))
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                }

                secondaryDockButton(
                    icon: "paperplane",
                    title: L10n.IOS.pushTicket,
                    tint: IOSTheme.text
                ) {
                    Task {
                        if await vm.pushTicket(), let msg = vm.statusMessage {
                            env.showToast(msg)
                        } else if !vm.isActionBusy {
                            IOSHaptics.warning()
                        }
                    }
                }

                secondaryDockButton(
                    icon: "archivebox",
                    title: L10n.IOS.archive,
                    tint: IOSTheme.riskDanger
                ) {
                    showArchiveDialog = true
                }
            }
        }
        .padding(.horizontal, IOSSpacing.md)
        .padding(.top, 12)
        .padding(.bottom, 10)
        .background(.ultraThinMaterial)
        .overlay(alignment: .top) {
            IOSHairlineDivider()
        }
    }

    private func secondaryDockButton(
        icon: String,
        title: String,
        tint: Color,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                Text(title)
                    .font(.system(size: 12, weight: .semibold))
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }
            .foregroundStyle(tint)
            .frame(maxWidth: .infinity, minHeight: 38)
            .background(Color.white.opacity(0.07), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                    .stroke(IOSTheme.hairline, lineWidth: 0.5)
            )
        }
        .buttonStyle(.iosCardPress)
        .disabled(vm.isActionBusy)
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

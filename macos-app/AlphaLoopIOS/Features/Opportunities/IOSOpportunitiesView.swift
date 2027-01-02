import SwiftUI

/// Editorial AI Signals, News, Radar & Price Alerts View (Pushed cleanly from Cockpit Pulse / Strategies).
/// - Zero nested boxes, zero pill-soup, native iOS `.segmented` control
struct IOSOpportunitiesView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: OpportunitiesViewModel
    private let initialSegment: IOSOpportunitiesSegment?

    @State private var researchSymbol = "BTC/USDT"
    @State private var researchHorizon = "short"
    @State private var researchExpanded = false
    @State private var archiveTarget: IOSSignalItem?
    @State private var localError: String?

    init(env: IOSAppEnvironment, initialSegment: IOSOpportunitiesSegment? = nil) {
        self.env = env
        self.initialSegment = initialSegment
        _vm = State(initialValue: OpportunitiesViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                Picker("", selection: $env.opportunitiesSegment) {
                    ForEach(IOSOpportunitiesSegment.allCases) { segment in
                        Text(segment.title).tag(segment)
                    }
                }
                .pickerStyle(.segmented)

                switch env.opportunitiesSegment {
                case .signals:
                    signalsContent
                case .news:
                    newsContent
                case .radar:
                    radarContent
                case .alerts:
                    alertsContent
                }
            }
            .padding(.horizontal, IOSSpacing.md)
            .padding(.top, IOSSpacing.xs)
            .padding(.bottom, 36)
        }
        .background(IOSTheme.background)
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabOpportunities)
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            if let initialSegment {
                env.opportunitiesSegment = initialSegment
            }
            vm.activeSegment = env.opportunitiesSegment
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.opportunitiesSegment) { _, newValue in
            guard vm.activeSegment != newValue else { return }
            IOSHaptics.selection()
            vm.activeSegment = newValue
            Task { await vm.refresh(force: true) }
        }
        .onChange(of: env.realtimeSocket.signalRevision) {
            vm.scheduleSignalRefresh()
        }
        .onChange(of: env.realtimeSocket.riskRevision) {
            vm.scheduleRiskRefresh()
        }
        .onChange(of: env.alertsRevision) {
            Task { await vm.refreshAlerts() }
        }
        .confirmationDialog(
            L10n.IOS.archive,
            isPresented: Binding(
                get: { archiveTarget != nil },
                set: { if !$0 { archiveTarget = nil } }
            ),
            titleVisibility: .visible
        ) {
            if let target = archiveTarget {
                Button("\(L10n.IOS.archive) · \(target.symbol)", role: .destructive) {
                    Task {
                        if await vm.archiveSignal(target) {
                            IOSHaptics.orderSuccess()
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                }
            }
            Button(L10n.IOS.cancel, role: .cancel) {}
        } message: {
            if let target = archiveTarget { Text(target.symbol) }
        }
    }

    // MARK: - Editorial Signals Stream (Zero Nested Dark Boxes)

    @ViewBuilder
    private var signalsContent: some View {
        if let loadError = vm.loadError {
            IOSStatusBanner(message: loadError, kind: .error, onRetry: { Task { await vm.refresh(force: true) } })
        }
        if let msg = vm.sectionErrors["signals"], vm.loadError == nil || !vm.signals.isEmpty {
            IOSStatusBanner(message: "\(msg) · \(L10n.IOS.staleDataMessage)", kind: .warning, onRetry: { Task { await vm.refresh(force: true) } })
        }
        sharedActionBanners

        if vm.isInitialLoading {
            IOSSkeletonRows(count: 4)
        } else if vm.shouldShowSignalsEmptyState {
            IOSEmptyStateView(
                title: L10n.IOS.emptySignalsTitle,
                message: L10n.zh("可运行 AI 自动发现获取最新量化信号。", en: "Run AI auto-discover to generate fresh quant signals."),
                systemImage: "sparkle.magnifyingglass",
                actionTitle: L10n.IOS.autoDiscover,
                action: {
                    Task {
                        if await vm.autoDiscover(openPaper: env.accountMode == .paper) {
                            env.showToast(vm.statusMessage ?? L10n.IOS.autoDiscover)
                        }
                    }
                }
            )
        } else {
            VStack(spacing: 0) {
                ForEach(Array(vm.signals.enumerated()), id: \.element.id) { idx, signal in
                    signalRow(signal)
                    if idx < vm.signals.count - 1 { IOSHairlineDivider() }
                }
            }
        }

        aiResearchDisclosureCard
    }

    private func signalRow(_ signal: IOSSignalItem) -> some View {
        let dirColor = signal.isShort ? env.gainDownColor : env.gainUpColor
        let rrText: String? = {
            guard let entry = signal.entryPrice, let sl = signal.stopLoss, let tp = signal.takeProfit,
                  abs(entry - sl) > 0, abs(tp - entry) > 0 else { return nil }
            return String(format: "%.1f× R:R", abs(tp - entry) / abs(entry - sl))
        }()

        return VStack(alignment: .leading, spacing: 9) {
            NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                VStack(alignment: .leading, spacing: 7) {
                    HStack(alignment: .firstTextBaseline) {
                        HStack(spacing: 6) {
                            Text(signal.symbol)
                                .font(.system(size: 16, weight: .semibold))
                                .foregroundStyle(IOSTheme.text)
                            Text(signal.isShort ? L10n.IOS.short : L10n.IOS.long)
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(dirColor)
                        }
                        Spacer()
                        Text("\(signal.confidencePct)% \(L10n.zh("置信度", en: "Conf"))")
                            .font(.system(size: 13, weight: .medium))
                            .monospacedDigit()
                            .foregroundStyle(IOSTheme.textSecondary)
                    }

                    Text(signal.displayThesis)
                        .font(.system(size: 14))
                        .foregroundStyle(IOSTheme.text.opacity(0.86))
                        .lineSpacing(2)
                        .lineLimit(3)
                        .frame(maxWidth: .infinity, alignment: .leading)

                    HStack(spacing: 6) {
                        Text("\(L10n.zh("入场", en: "Entry")) \(signal.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                        Text("·")
                        Text("SL \(signal.stopLoss.map { IOSTheme.formatPrice($0) } ?? "—")")
                        Text("·")
                        Text("TP \(signal.takeProfit.map { IOSTheme.formatPrice($0) } ?? "—")")
                        if let rrText {
                            Text("·")
                            Text(rrText).foregroundStyle(env.gainUpColor)
                        }
                    }
                    .font(.system(size: 12, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.82)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("signal-link-\(signal.id)")

            HStack(spacing: 8) {
                Button {
                    IOSHaptics.selection()
                    env.present(.follow(IOSFollowDraft.fromSignal(signal)))
                } label: {
                    Text(L10n.IOS.follow)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(IOSTheme.primaryActionFg)
                        .padding(.horizontal, 18)
                        .frame(height: 34)
                        .background(IOSTheme.primaryActionBg, in: Capsule())
                }
                .buttonStyle(.iosCardPress)
                .disabled(vm.actionBusy)

                Button {
                    Task {
                        if await vm.observePaper(signal) {
                            env.portfolioRevision += 1
                            env.showToast(L10n.zh("已加入模拟观察仓", en: "Added to paper watch"))
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                } label: {
                    Text(L10n.IOS.observePaper)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(IOSTheme.text)
                        .padding(.horizontal, 13)
                        .frame(height: 34)
                        .background(IOSTheme.surface, in: Capsule())
                }
                .buttonStyle(.iosCardPress)
                .disabled(vm.actionBusy)

                Spacer()

                Menu {
                    Button(L10n.IOS.pushTicket) {
                        Task {
                            if await vm.pushTicket(signal), let msg = vm.statusMessage {
                                env.showToast(msg)
                            } else if !vm.actionBusy {
                                IOSHaptics.warning()
                            }
                        }
                    }
                    .disabled(vm.actionBusy)
                    Button(L10n.IOS.archive, role: .destructive) {
                        archiveTarget = signal
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                        .frame(width: 32, height: 32)
                }
            }
            .padding(.top, 2)
        }
        .padding(.vertical, 14)
    }

    private var aiResearchDisclosureCard: some View {
        DisclosureGroup(isExpanded: $researchExpanded) {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack(spacing: IOSSpacing.xs) {
                    TextField("BTC/USDT", text: $researchSymbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .font(IOSTheme.monoMetric)
                        .padding(.horizontal, IOSSpacing.sm)
                        .frame(height: 40)
                        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))

                    Button {
                        Task {
                            let ok = await vm.launchResearch(symbol: researchSymbol, horizon: researchHorizon)
                            if ok {
                                IOSHaptics.orderSuccess()
                                if let msg = vm.statusMessage { env.showToast(msg) }
                            } else {
                                IOSHaptics.warning()
                            }
                        }
                    } label: {
                        HStack(spacing: 4) {
                            if vm.researchBusy { ProgressView().controlSize(.small) }
                            Text(L10n.IOS.launchResearch)
                                .font(.system(size: 13, weight: .semibold))
                        }
                        .foregroundStyle(IOSTheme.primaryActionFg)
                        .padding(.horizontal, 14)
                        .frame(height: 40)
                        .background(IOSTheme.primaryActionBg, in: Capsule())
                    }
                    .buttonStyle(.plain)
                    .disabled(vm.researchBusy || researchSymbol.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }

                Picker(L10n.IOS.researchHorizon, selection: $researchHorizon) {
                    Text(L10n.IOS.horizonShort).tag("short")
                    Text(L10n.IOS.horizonMedium).tag("medium")
                    Text(L10n.IOS.horizonLong).tag("long")
                }
                .pickerStyle(.segmented)

                if !vm.researchRuns.isEmpty {
                    IOSHairlineDivider()
                    ForEach(vm.researchRuns.prefix(6)) { run in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text(run.symbol).font(IOSTheme.bodyStrong).foregroundStyle(IOSTheme.text)
                                if let rating = run.rating, !rating.isEmpty {
                                    Text(rating).font(.system(size: 12, weight: .semibold)).foregroundStyle(IOSTheme.textSecondary)
                                }
                                Spacer()
                                Text(run.status.uppercased()).font(.system(size: 11)).foregroundStyle(IOSTheme.textMuted)
                            }
                            if let decision = run.finalDecision, !decision.isEmpty {
                                Text(decision).font(IOSTheme.captionText).foregroundStyle(IOSTheme.textSecondary).lineLimit(2)
                            }
                        }
                    }
                }
            }
            .padding(.top, IOSSpacing.sm)
        } label: {
            Text(L10n.IOS.aiResearch)
                .font(IOSTheme.bodyStrong)
                .foregroundStyle(IOSTheme.text)
        }
        .tint(IOSTheme.textSecondary)
        .iosCard(padding: IOSSpacing.md)
    }

    // MARK: - Editorial News Digest

    @ViewBuilder
    private var newsContent: some View {
        if let localError {
            IOSStatusBanner(message: localError, kind: .error, onDismiss: { self.localError = nil })
        }
        if let msg = vm.sectionErrors["news"] {
            IOSStatusBanner(message: "\(msg) · \(L10n.IOS.staleDataMessage)", kind: .warning, onRetry: { Task { await vm.refresh(force: true) } })
        }

        if vm.newsDigest == nil && vm.isLoading && !vm.hasLoadedOnce {
            IOSSkeletonRows(count: 3)
        } else if let digest = vm.newsDigest {
            if let block = digest.digest {
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    Text(block.headline)
                        .font(.system(size: 17, weight: .bold))
                        .foregroundStyle(IOSTheme.text)
                        .fixedSize(horizontal: false, vertical: true)

                    HStack(spacing: 14) {
                        Text("▲ \(block.bullishCount)").font(.system(size: 13, weight: .semibold)).foregroundStyle(env.gainUpColor)
                        Text("▼ \(block.bearishCount)").font(.system(size: 13, weight: .semibold)).foregroundStyle(env.gainDownColor)
                        Spacer()
                        Button {
                            Task {
                                do {
                                    let resp = try await IOSBrokerAPI(client: env.client).sendDailyDigest()
                                    env.showToast(resp.message ?? L10n.IOS.pushDigest)
                                } catch {
                                    localError = IOSActionErrorText.format(error)
                                }
                            }
                        } label: {
                            Text(L10n.IOS.pushDigest)
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(IOSTheme.text)
                        }
                        .buttonStyle(.plain)
                    }

                    IOSHairlineDivider()

                    ForEach(Array(block.bullets.enumerated()), id: \.element.id) { idx, bullet in
                        VStack(alignment: .leading, spacing: 3) {
                            HStack {
                                Text(bullet.theme)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.text)
                                Spacer()
                                Text(localizedSentiment(bullet.sentiment))
                                    .font(.system(size: 12, weight: .semibold))
                                    .foregroundStyle(sentimentColor(bullet.sentiment))
                            }
                            Text(bullet.summary)
                                .font(.system(size: 13))
                                .foregroundStyle(IOSTheme.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(.vertical, 6)
                        if idx < block.bullets.count - 1 { IOSHairlineDivider() }
                    }
                }
                .iosCard(padding: IOSSpacing.md)
            }

            VStack(spacing: 0) {
                ForEach(Array(digest.timeline.enumerated()), id: \.element.id) { idx, item in
                    VStack(alignment: .leading, spacing: 5) {
                        Text(item.title)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        HStack(spacing: 6) {
                            Text(item.source.isEmpty ? (item.author.isEmpty ? "—" : item.author) : item.source)
                                .foregroundStyle(IOSTheme.text)
                            Text("· \(shortTime(item.publishedAt))")
                                .foregroundStyle(IOSTheme.textMuted)
                            Spacer()
                            if !item.sentimentLabel.isEmpty {
                                Text(localizedSentiment(item.sentimentLabel))
                                    .foregroundStyle(item.sentimentScore > 0.05 ? env.gainUpColor : (item.sentimentScore < -0.05 ? env.gainDownColor : IOSTheme.textSecondary))
                            }
                        }
                        .font(.system(size: 12, weight: .medium))

                        if let takeaway = item.aiTakeaway, !takeaway.isEmpty {
                            Text(takeaway)
                                .font(.system(size: 13))
                                .foregroundStyle(IOSTheme.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.vertical, 12)
                    if idx < digest.timeline.count - 1 { IOSHairlineDivider() }
                }
            }
        } else if vm.hasLoadedOnce {
            IOSEmptyStateView(
                title: L10n.IOS.emptyNewsTitle,
                message: L10n.zh("下拉刷新获取最新 AI 市场快讯。", en: "Pull to refresh for the latest AI market digest."),
                systemImage: "newspaper"
            )
        }
    }

    // MARK: - Radar

    @ViewBuilder
    private var radarContent: some View {
        HStack {
            IOSSectionLabel(text: L10n.IOS.manipulationRadar)
            Spacer()
            Button {
                Task {
                    if await vm.runScan() {
                        IOSHaptics.lightTap()
                        env.showToast(L10n.IOS.runScan)
                    } else {
                        IOSHaptics.warning()
                    }
                }
            } label: {
                Text(L10n.IOS.runScan)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(IOSTheme.primaryActionFg)
                    .padding(.horizontal, 14)
                    .frame(height: 32)
                    .background(IOSTheme.primaryActionBg, in: Capsule())
            }
            .buttonStyle(.plain)
            .disabled(vm.actionBusy)
        }

        sharedActionBanners

        let cases = vm.radar?.activeCases ?? []
        if cases.isEmpty {
            if vm.sectionErrors["radar"] == nil && vm.hasLoadedOnce {
                IOSEmptyStateView(
                    title: L10n.zh("暂无操纵异动预警", en: "No Active Manipulation Alerts"),
                    message: L10n.zh("盘口深度与资金流结构健康。", en: "Orderbook and flow look clean."),
                    systemImage: "checkmark.shield"
                )
            }
        } else {
            VStack(spacing: 0) {
                ForEach(Array(cases.prefix(20).enumerated()), id: \.element.id) { idx, item in
                    Button { env.inspectSymbol(item.symbol) } label: {
                        HStack(spacing: 11) {
                            IOSAssetGlyph(symbol: item.symbol, size: 34)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.symbol).font(IOSTheme.bodyStrong).foregroundStyle(IOSTheme.text)
                                Text("\(item.manipulationType) · \(item.lifecycleStage)")
                                    .font(.system(size: 12))
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                            Spacer()
                            Text(String(format: "%.0f%%", item.normalizedConfidencePct))
                                .font(.system(size: 14, weight: .semibold))
                                .foregroundStyle(IOSTheme.warning)
                        }
                        .padding(.vertical, 12)
                    }
                    .buttonStyle(.plain)
                    if idx < min(cases.count, 20) - 1 { IOSHairlineDivider() }
                }
            }
        }

        if !vm.scanHits.isEmpty {
            IOSSectionLabel(text: L10n.zh("异动扫描命中", en: "Anomaly Hits"))
            VStack(spacing: 0) {
                ForEach(Array(vm.scanHits.enumerated()), id: \.element.id) { idx, hit in
                    Button { env.inspectSymbol(hit.symbol, entryPrice: hit.effectivePrice) } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(hit.symbol).font(IOSTheme.bodyStrong).foregroundStyle(IOSTheme.text)
                                Spacer()
                                if let pct = hit.changePct24h {
                                    PnLText(value: pct, color: env.gainColor(for: pct), format: .percent, font: IOSTheme.mono)
                                }
                            }
                            Text(hit.displaySummary).font(IOSTheme.captionText).foregroundStyle(IOSTheme.textSecondary)
                        }
                        .padding(.vertical, 12)
                    }
                    .buttonStyle(.plain)
                    if idx < vm.scanHits.count - 1 { IOSHairlineDivider() }
                }
            }
        }
    }

    // MARK: - Alerts

    @ViewBuilder
    private var alertsContent: some View {
        HStack {
            IOSSectionLabel(text: L10n.IOS.segAlerts)
            Spacer()
            Button {
                env.present(.alertEditor(symbol: nil, referencePrice: nil))
            } label: {
                Label(L10n.IOS.newAlert, systemImage: "plus")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(IOSTheme.primaryActionFg)
                    .padding(.horizontal, 14)
                    .frame(height: 34)
                    .background(IOSTheme.primaryActionBg, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("new-alert-button")
        }

        sharedActionBanners

        if vm.isLoading && !vm.hasLoadedOnce && vm.alerts.isEmpty {
            IOSSkeletonRows(count: 3)
        } else if vm.shouldShowAlertsEmptyState {
            IOSEmptyStateView(
                title: L10n.IOS.emptyAlertsTitle,
                message: L10n.zh("设置价格、涨跌幅或 RSI 条件提醒。", en: "Create price, change %, or RSI condition alerts."),
                systemImage: "bell.badge",
                actionTitle: L10n.IOS.newAlert,
                action: { env.present(.alertEditor(symbol: nil, referencePrice: nil)) }
            )
        } else {
            VStack(spacing: 0) {
                ForEach(Array(vm.alerts.enumerated()), id: \.element.id) { idx, rule in
                    alertRuleRow(rule)
                    if idx < vm.alerts.count - 1 { IOSHairlineDivider() }
                }
            }
        }
    }

    private func alertRuleRow(_ rule: IOSAlertRule) -> some View {
        let cond = IOSAlertCondition.from(rule.conditionType)
        let busy = vm.alertBusyIDs.contains(rule.id)

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 11) {
                IOSAssetGlyph(symbol: rule.symbol, size: 34)
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(rule.symbol) · \(cond.label)")
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.text)
                    Text("\(cond.formattedThreshold(rule.threshold)) · \(L10n.IOS.cooldownMinutes) \(rule.cooldownMinutes)m")
                        .font(.system(size: 12))
                        .monospacedDigit()
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
            }

            if !rule.note.isEmpty {
                Text(rule.note)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .padding(.leading, 45)
            }

            HStack(spacing: 8) {
                Button {
                    Task {
                        if await vm.toggleAlert(rule) { IOSHaptics.selection() } else { IOSHaptics.warning() }
                    }
                } label: {
                    Text(rule.enabled ? L10n.IOS.enabled : L10n.IOS.disabled)
                        .font(.system(size: 13, weight: .semibold))
                        .padding(.horizontal, 14)
                        .frame(height: 32)
                        .background(rule.enabled ? IOSTheme.primaryActionBg : IOSTheme.surface, in: Capsule())
                        .foregroundStyle(rule.enabled ? IOSTheme.primaryActionFg : IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .disabled(busy)
                .accessibilityIdentifier("toggle-alert-\(rule.id)")

                Spacer()

                Button {
                    Task {
                        if await vm.deleteAlert(rule) { IOSHaptics.lightTap() } else { IOSHaptics.warning() }
                    }
                } label: {
                    Text(L10n.IOS.delete)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(IOSTheme.riskDanger)
                }
                .buttonStyle(.plain)
                .disabled(busy)
                .accessibilityIdentifier("delete-alert-\(rule.id)")
            }
            .padding(.leading, 45)
        }
        .padding(.vertical, 12)
    }

    // MARK: - Helpers

    @ViewBuilder
    private var sharedActionBanners: some View {
        if let actionError = vm.actionError, !actionError.isEmpty {
            IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let status = vm.statusMessage, !status.isEmpty {
            IOSStatusBanner(message: status, kind: .success, onDismiss: { vm.statusMessage = nil })
        }
    }

    private func localizedSentiment(_ raw: String) -> String {
        switch raw.lowercased() {
        case "bullish": return L10n.zh("偏多", en: "Bullish")
        case "bearish": return L10n.zh("偏空", en: "Bearish")
        case "neutral": return L10n.zh("中性", en: "Neutral")
        default: return raw
        }
    }

    private func sentimentColor(_ raw: String) -> Color {
        switch raw.lowercased() {
        case "bullish": return env.gainUpColor
        case "bearish": return env.gainDownColor
        default: return IOSTheme.textSecondary
        }
    }

    private func shortTime(_ raw: String) -> String {
        if let tIdx = raw.firstIndex(of: "T") {
            let after = raw[raw.index(after: tIdx)...]
            return String(after.prefix(5))
        }
        return String(raw.prefix(16))
    }
}

import SwiftUI

struct IOSOpportunitiesView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: OpportunitiesViewModel

    @State private var researchSymbol = "BTC/USDT"
    @State private var researchHorizon = "short"
    @State private var researchExpanded = false
    @State private var archiveTarget: IOSSignalItem?
    @State private var localError: String?
    @Namespace private var segNamespace

    init(env: IOSAppEnvironment) {
        self.env = env
        _vm = State(initialValue: OpportunitiesViewModel(env: env))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                segmentBar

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
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabOpportunities)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                IOSChannelNavPill(mode: env.accountMode) { target in
                    env.switchAccountMode(to: target)
                }
            }
        }
        .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
            vm.activeSegment = env.opportunitiesSegment
            await vm.runLifecycle(client: env.client, accountMode: env.accountMode)
        }
        .refreshable {
            await vm.refresh(force: true)
        }
        .onChange(of: env.opportunitiesSegment) { _, newValue in
            guard vm.activeSegment != newValue else { return }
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
            if let target = archiveTarget {
                Text(target.symbol)
            }
        }
    }

    // MARK: - Smooth MatchedGeometryEffect Frosted Segmented Capsule

    private var segmentBar: some View {
        HStack(spacing: IOSSpacing.xxs) {
            ForEach(IOSOpportunitiesSegment.allCases) { segment in
                let active = env.opportunitiesSegment == segment
                Button {
                    guard !active else { return }
                    IOSHaptics.selection()
                    withAnimation(.spring(response: 0.30, dampingFraction: 0.80)) {
                        env.opportunitiesSegment = segment
                    }
                } label: {
                    Text(segment.title)
                        .font(IOSTheme.bodyStrong)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, minHeight: 38)
                        .background {
                            if active {
                                Capsule()
                                    .fill(env.accountMode.accentColor.opacity(0.18))
                                    .overlay(
                                        Capsule().stroke(env.accountMode.accentColor.opacity(0.45), lineWidth: 0.75)
                                    )
                                    .matchedGeometryEffect(id: "oppSegPill", in: segNamespace)
                            }
                        }
                        .foregroundStyle(active ? env.accountMode.accentColor : IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(4)
        .background(IOSTheme.card, in: Capsule())
        .overlay(
            Capsule()
                .stroke(IOSTheme.hairline, lineWidth: 0.75)
        )
    }

    // MARK: - Signals + Collapsible AI Research Card

    @ViewBuilder
    private var signalsContent: some View {
        if let loadError = vm.loadError {
            IOSStatusBanner(
                message: loadError,
                kind: .error,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
        if let msg = vm.sectionErrors["signals"], vm.loadError == nil || !vm.signals.isEmpty {
            IOSStatusBanner(
                message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }
        ForEach(swrKeys(excluding: ["signals"]), id: \.self) { key in
            if let msg = vm.sectionErrors[key] {
                IOSStatusBanner(
                    message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                    kind: .warning,
                    onRetry: { Task { await vm.refresh(force: true) } }
                )
            }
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
            .iosCard()
        } else {
            ForEach(vm.signals) { signal in
                signalCard(signal)
            }
        }

        aiResearchDisclosureCard
    }

    private func signalCard(_ signal: IOSSignalItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack(spacing: IOSSpacing.sm) {
                        IOSAssetGlyph(symbol: signal.symbol, size: 36)
                        VStack(alignment: .leading, spacing: 3) {
                            HStack(spacing: 6) {
                                Text(signal.symbol)
                                    .font(IOSTheme.cardTitle)
                                    .foregroundStyle(IOSTheme.text)
                                IOSBadge(
                                    text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                                    color: signal.isShort ? env.gainDownColor : env.gainUpColor
                                )
                            }
                            Text(signal.sourceType ?? L10n.zh("AI 量化引擎", en: "AI Quant Engine"))
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            Text("\(signal.confidencePct)%")
                                .font(IOSTheme.monoMetric)
                                .monospacedDigit()
                                .foregroundStyle(env.accountMode.accentColor)
                            Text(L10n.zh("置信度", en: "Conf."))
                                .font(.system(size: 9, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }

                    Text(signal.displayThesis)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .lineLimit(3)
                        .frame(maxWidth: .infinity, alignment: .leading)

                    HStack(spacing: IOSSpacing.sm) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(L10n.IOS.entryPrice)
                                .font(.system(size: 10, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                            Text(signal.entryPrice.map { IOSTheme.formatPrice($0) } ?? "—")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.text)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)

                        VStack(alignment: .leading, spacing: 2) {
                            Text("TP")
                                .font(.system(size: 10, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                            Text(signal.takeProfit.map { IOSTheme.formatPrice($0) } ?? "—")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(env.gainUpColor)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)

                        VStack(alignment: .trailing, spacing: 2) {
                            Text("SL")
                                .font(.system(size: 10, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                            Text(signal.stopLoss.map { IOSTheme.formatPrice($0) } ?? "—")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.riskDanger)
                        }
                        .frame(maxWidth: .infinity, alignment: .trailing)
                    }
                    .padding(.horizontal, IOSSpacing.sm)
                    .padding(.vertical, IOSSpacing.xs)
                    .background(IOSTheme.background.opacity(0.65), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                            .stroke(IOSTheme.hairline, lineWidth: 0.5)
                    )

                    if let entry = signal.entryPrice {
                        IOSRiskRewardBar(
                            entry: entry,
                            stopLoss: signal.stopLoss,
                            takeProfit: signal.takeProfit,
                            upColor: env.gainUpColor
                        )
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("signal-link-\(signal.id)")

            IOSHairlineDivider()

            HStack(spacing: IOSSpacing.xs) {
                Button {
                    IOSHaptics.selection()
                    env.present(.follow(IOSFollowDraft.fromSignal(signal)))
                } label: {
                    Text(L10n.IOS.follow)
                        .font(IOSTheme.captionText)
                        .fontWeight(.semibold)
                        .foregroundStyle(IOSTheme.onAccent)
                        .padding(.horizontal, 16)
                        .frame(height: 36)
                        .background(env.accountMode.accentColor, in: Capsule())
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
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.text)
                        .padding(.horizontal, 12)
                        .frame(height: 36)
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
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(width: 34, height: 34)
                        .background(IOSTheme.surface, in: Circle())
                }
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    // Collapsible AI Research Bento (eliminates raw exposed form clutter on the primary signal feed)
    private var aiResearchDisclosureCard: some View {
        DisclosureGroup(isExpanded: $researchExpanded) {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack(spacing: IOSSpacing.xs) {
                    TextField("BTC/USDT", text: $researchSymbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .font(IOSTheme.mono)
                        .padding(.horizontal, IOSSpacing.sm)
                        .frame(height: 40)
                        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                .stroke(IOSTheme.hairline, lineWidth: 0.5)
                        )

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
                            if vm.researchBusy { ProgressView().controlSize(.small).tint(IOSTheme.onAccent) }
                            Text(L10n.IOS.launchResearch)
                                .font(IOSTheme.captionText)
                                .fontWeight(.semibold)
                                .lineLimit(1)
                        }
                        .foregroundStyle(IOSTheme.onAccent)
                        .padding(.horizontal, 14)
                        .frame(height: 40)
                        .background(env.accountMode.accentColor, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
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
                        VStack(alignment: .leading, spacing: 3) {
                            HStack(spacing: 6) {
                                Text(run.symbol)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.text)
                                IOSBadge(text: run.status.uppercased(), color: IOSTheme.info)
                                if let rating = run.rating, !rating.isEmpty {
                                    IOSBadge(text: rating, color: env.accountMode.accentColor)
                                }
                                Spacer()
                            }
                            if let decision = run.finalDecision, !decision.isEmpty {
                                Text(decision)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                                    .lineLimit(2)
                            }
                        }
                    }
                }
            }
            .padding(.top, IOSSpacing.sm)
        } label: {
            HStack(spacing: IOSSpacing.sm) {
                IOSSettingsIconTile(systemImage: "sparkles", tint: IOSTheme.info)
                VStack(alignment: .leading, spacing: 2) {
                    Text(L10n.IOS.aiResearch)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.text)
                    Text(L10n.zh("按需发起多智能体深度研报分析", en: "Launch on-demand multi-agent research"))
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textMuted)
                }
            }
        }
        .tint(IOSTheme.textSecondary)
        .iosCard(padding: IOSSpacing.sm)
    }

    // MARK: - News

    @ViewBuilder
    private var newsContent: some View {
        if let localError {
            IOSStatusBanner(message: localError, kind: .error, onDismiss: { self.localError = nil })
        }
        if let msg = vm.sectionErrors["news"] {
            IOSStatusBanner(
                message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refresh(force: true) } }
            )
        }

        if vm.newsDigest == nil && vm.isLoading && !vm.hasLoadedOnce {
            IOSSkeletonRows(count: 3)
        } else if vm.newsDigest == nil && vm.sectionErrors["news"] == nil && vm.hasLoadedOnce {
            IOSEmptyStateView(
                title: L10n.IOS.emptyNewsTitle,
                message: L10n.zh("下拉刷新获取最新 AI 市场快讯。", en: "Pull to refresh for the latest AI market digest."),
                systemImage: "newspaper"
            )
            .iosCard()
        } else if let digest = vm.newsDigest {
            if let block = digest.digest {
                VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                    HStack(alignment: .top) {
                        Text(block.headline)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        IOSBadge(text: block.marketTone.uppercased(), color: env.accountMode.accentColor)
                    }
                    HStack(spacing: IOSSpacing.md) {
                        Text("↑ \(block.bullishCount)")
                            .font(IOSTheme.mono)
                            .foregroundStyle(env.gainUpColor)
                        Text("↓ \(block.bearishCount)")
                            .font(IOSTheme.mono)
                            .foregroundStyle(env.gainDownColor)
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
                            Label(L10n.IOS.pushDigest, systemImage: "paperplane")
                                .font(IOSTheme.captionText)
                                .foregroundStyle(env.accountMode.accentColor)
                        }
                        .buttonStyle(.plain)
                    }
                    ForEach(block.bullets) { bullet in
                        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                            HStack {
                                Text(bullet.theme)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(env.accountMode.accentColor)
                                Spacer()
                                Text(bullet.sentiment)
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(bullet.sentiment.lowercased() == "bullish" ? env.gainUpColor : (bullet.sentiment.lowercased() == "bearish" ? env.gainDownColor : IOSTheme.textSecondary))
                            }
                            Text(bullet.summary)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(IOSSpacing.sm)
                        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    }
                }
                .iosCard()
            }

            ForEach(digest.timeline) { item in
                VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                    Text(item.title)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: IOSSpacing.xs) {
                        Text(item.source.isEmpty ? (item.author.isEmpty ? "—" : item.author) : item.source)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(env.accountMode.accentColor)
                        Text(item.publishedAt)
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                            .lineLimit(1)
                        Spacer()
                        if !item.sentimentLabel.isEmpty {
                            Text(item.sentimentLabel)
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(item.sentimentScore > 0.05 ? env.gainUpColor : (item.sentimentScore < -0.05 ? env.gainDownColor : IOSTheme.textSecondary))
                        }
                    }
                    if let takeaway = item.aiTakeaway, !takeaway.isEmpty {
                        Text(takeaway)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .iosCard(padding: IOSSpacing.sm)
            }
        }
    }

    // MARK: - Anti-Manipulation Radar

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
                HStack(spacing: 4) {
                    if vm.actionBusy { ProgressView().controlSize(.small).tint(IOSTheme.onAccent) }
                    Image(systemName: "dot.radiowaves.left.and.right")
                        .font(.system(size: 11, weight: .bold))
                    Text(L10n.IOS.runScan)
                        .font(IOSTheme.captionText)
                        .fontWeight(.semibold)
                }
                .foregroundStyle(IOSTheme.onAccent)
                .padding(.horizontal, 12)
                .frame(height: 32)
                .background(env.accountMode.accentColor, in: Capsule())
            }
            .buttonStyle(.plain)
            .disabled(vm.actionBusy)
        }

        sharedActionBanners

        ForEach(swrKeys(excluding: []), id: \.self) { key in
            if let msg = vm.sectionErrors[key] {
                IOSStatusBanner(
                    message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                    kind: .warning,
                    onRetry: { Task { await vm.refresh(force: true) } }
                )
            }
        }

        let cases = vm.radar?.activeCases ?? []
        if cases.isEmpty {
            if vm.sectionErrors["radar"] == nil && vm.hasLoadedOnce {
                IOSEmptyStateView(
                    title: L10n.zh("暂无操纵异动预警", en: "No Active Manipulation Alerts"),
                    message: L10n.zh("盘口深度与资金流结构健康，未检测到明显洗盘/插针。", en: "Orderbook and flow look clean."),
                    systemImage: "checkmark.shield"
                )
                .iosCard()
            }
        } else {
            ForEach(cases.prefix(20)) { item in
                Button {
                    env.inspectSymbol(item.symbol)
                } label: {
                    HStack(spacing: IOSSpacing.sm) {
                        IOSAssetGlyph(symbol: item.symbol, size: 34)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.symbol)
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.text)
                            Text("\(item.manipulationType) · \(item.lifecycleStage)")
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                        Spacer()
                        IOSBadge(
                            text: String(format: "%.0f%%", item.normalizedConfidencePct),
                            color: IOSTheme.warning
                        )
                    }
                }
                .buttonStyle(.plain)
                .iosCard(padding: IOSSpacing.sm)
            }
        }

        if !vm.scanHits.isEmpty {
            IOSSectionLabel(text: L10n.zh("异动扫描命中", en: "Anomaly Hits"))
            ForEach(vm.scanHits) { hit in
                VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                    HStack(spacing: IOSSpacing.sm) {
                        IOSAssetGlyph(symbol: hit.symbol, size: 32)
                        Button {
                            env.inspectSymbol(hit.symbol, entryPrice: hit.effectivePrice)
                        } label: {
                            Text(hit.symbol)
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.text)
                        }
                        .buttonStyle(.plain)
                        if let score = hit.score {
                            IOSBadge(text: String(format: "%.0f", score), color: env.accountMode.accentColor)
                        }
                        Spacer()
                        if let pct = hit.changePct24h {
                            PnLText(value: pct, color: env.gainColor(for: pct), format: .percent, font: IOSTheme.mono)
                        }
                    }
                    Text(hit.displaySummary)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .iosCard(padding: IOSSpacing.sm)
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
                    .font(IOSTheme.captionText)
                    .fontWeight(.semibold)
                    .foregroundStyle(IOSTheme.onAccent)
                    .padding(.horizontal, 12)
                    .frame(height: 36)
                    .background(env.accountMode.accentColor, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("new-alert-button")
        }

        sharedActionBanners
        if let msg = vm.sectionErrors["alerts"] {
            IOSStatusBanner(
                message: "\(msg) · \(L10n.IOS.staleDataMessage)",
                kind: .warning,
                onRetry: { Task { await vm.refreshAlerts() } }
            )
        }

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
            .iosCard()
        } else {
            ForEach(vm.alerts) { rule in
                alertRuleCard(rule)
            }
        }
    }

    private func alertRuleCard(_ rule: IOSAlertRule) -> some View {
        let cond = IOSAlertCondition.from(rule.conditionType)
        let busy = vm.alertBusyIDs.contains(rule.id)

        return VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: rule.symbol, size: 34)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text(rule.symbol)
                            .font(IOSTheme.bodyStrong)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(text: cond.label, color: env.accountMode.accentColor)
                    }
                    Text("\(cond.formattedThreshold(rule.threshold)) · \(L10n.IOS.cooldownMinutes) \(rule.cooldownMinutes)m")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                if busy {
                    ProgressView().controlSize(.small).tint(env.accountMode.accentColor)
                }
            }

            if !rule.note.isEmpty {
                Text(rule.note)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            IOSHairlineDivider()

            HStack(spacing: IOSSpacing.xs) {
                Button {
                    Task {
                        if await vm.toggleAlert(rule) {
                            IOSHaptics.selection()
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: rule.enabled ? "bell.fill" : "bell.slash")
                            .font(.system(size: 12, weight: .semibold))
                        Text(rule.enabled ? L10n.IOS.enabled : L10n.IOS.disabled)
                            .font(IOSTheme.captionText)
                            .fontWeight(.semibold)
                    }
                    .padding(.horizontal, 14)
                    .frame(height: 36)
                    .background(
                        rule.enabled ? env.accountMode.accentColor.opacity(0.16) : IOSTheme.surface,
                        in: Capsule()
                    )
                    .foregroundStyle(rule.enabled ? env.accountMode.accentColor : IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .disabled(busy)
                .accessibilityIdentifier("toggle-alert-\(rule.id)")

                Spacer()

                Button {
                    Task {
                        if await vm.deleteAlert(rule) {
                            IOSHaptics.lightTap()
                        } else {
                            IOSHaptics.warning()
                        }
                    }
                } label: {
                    Text(L10n.IOS.delete)
                        .font(IOSTheme.captionText)
                        .fontWeight(.semibold)
                        .foregroundStyle(IOSTheme.riskDanger)
                        .padding(.horizontal, 12)
                        .frame(height: 36)
                        .background(IOSTheme.riskDanger.opacity(0.12), in: Capsule())
                }
                .buttonStyle(.plain)
                .disabled(busy)
                .accessibilityIdentifier("delete-alert-\(rule.id)")
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    // MARK: - Shared helpers

    @ViewBuilder
    private var sharedActionBanners: some View {
        if let actionError = vm.actionError, !actionError.isEmpty {
            IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let status = vm.statusMessage, !status.isEmpty {
            IOSStatusBanner(message: status, kind: .success, onDismiss: { vm.statusMessage = nil })
        }
    }

    private func swrKeys(excluding excluded: Set<String>) -> [String] {
        vm.sectionErrors.keys.filter { !excluded.contains($0) }.sorted()
    }
}

import SwiftUI

struct IOSOpportunitiesView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var vm: OpportunitiesViewModel

    @State private var researchSymbol = "BTC/USDT"
    @State private var researchHorizon = "short"
    @State private var archiveTarget: IOSSignalItem?
    @State private var localError: String?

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
            .padding(.top, IOSSpacing.sm)
            .padding(.bottom, IOSSpacing.xl)
        }
        .background(IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor))
        .iosGlassNavigationChrome()
        .navigationTitle(L10n.IOS.tabOpportunities)
        .navigationBarTitleDisplayMode(.inline)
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

    private var segmentBar: some View {
        HStack(spacing: IOSSpacing.xxs) {
            ForEach(IOSOpportunitiesSegment.allCases) { segment in
                let active = env.opportunitiesSegment == segment
                Button {
                    guard !active else { return }
                    IOSHaptics.selection()
                    withAnimation(.spring(response: 0.28, dampingFraction: 0.82)) {
                        env.opportunitiesSegment = segment
                    }
                } label: {
                    Text(segment.title)
                        .font(IOSTheme.bodyStrong)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, minHeight: 40)
                        .background(
                            active ? env.accountMode.accentColor.opacity(0.16) : Color.clear,
                            in: Capsule()
                        )
                        .overlay(
                            Capsule()
                                .stroke(active ? env.accountMode.accentColor.opacity(0.45) : Color.clear, lineWidth: 0.75)
                        )
                        .foregroundStyle(active ? env.accountMode.accentColor : IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(IOSSpacing.xxs)
        .background(.ultraThinMaterial, in: Capsule())
        .overlay(
            Capsule()
                .stroke(
                    LinearGradient(
                        colors: [Color.white.opacity(0.22), Color.white.opacity(0.06)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: 0.75
                )
        )
    }

    // MARK: - Signals + AI Research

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

        aiResearchSection
    }

    private func signalCard(_ signal: IOSSignalItem) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            NavigationLink(value: IOSRoute.signalDetail(signal.id)) {
                VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                    HStack(spacing: IOSSpacing.xs) {
                        Text(signal.symbol)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(
                            text: signal.isShort ? L10n.IOS.short : L10n.IOS.long,
                            color: signal.isShort ? env.gainDownColor : env.gainUpColor
                        )
                        IOSBadge(text: "\(signal.confidencePct)%", color: IOSTheme.accent)
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                    }

                    Text(signal.displayThesis)
                        .font(IOSTheme.bodyText)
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
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("signal-link-\(signal.id)")

            IOSHairlineDivider()

            HStack(spacing: IOSSpacing.xs) {
                Button {
                    env.present(.follow(IOSFollowDraft.fromSignal(signal)))
                } label: {
                    Text(L10n.IOS.follow)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.onAccent)
                        .padding(.horizontal, IOSSpacing.md)
                        .frame(minHeight: 44)
                        .background(IOSTheme.accent, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                }
                .buttonStyle(.plain)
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
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(minHeight: 44)
                }
                .buttonStyle(.plain)
                .foregroundStyle(IOSTheme.accent)
                .disabled(vm.actionBusy)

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
                    Image(systemName: "ellipsis.circle")
                        .font(IOSTheme.cardTitle)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .frame(width: 44, height: 44)
                }
            }
        }
        .iosCard()
    }

    private var aiResearchSection: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.aiResearch)

            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                HStack(spacing: IOSSpacing.xs) {
                    TextField("BTC/USDT", text: $researchSymbol)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .font(IOSTheme.mono)
                        .padding(.horizontal, IOSSpacing.sm)
                        .frame(minHeight: 44)
                        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                .stroke(IOSTheme.border, lineWidth: 1)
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
                        HStack(spacing: IOSSpacing.xxs) {
                            if vm.researchBusy { ProgressView().controlSize(.small).tint(IOSTheme.onAccent) }
                            Text(L10n.IOS.launchResearch)
                                .font(IOSTheme.bodyStrong)
                                .lineLimit(1)
                                .minimumScaleFactor(0.8)
                        }
                    }
                    .buttonStyle(.iosPrimary)
                    .frame(width: 148)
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
                    ForEach(vm.researchRuns.prefix(8)) { run in
                        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                            HStack(spacing: IOSSpacing.xs) {
                                Text(run.symbol)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.text)
                                IOSBadge(text: run.status.uppercased(), color: IOSTheme.info)
                                if let rating = run.rating, !rating.isEmpty {
                                    IOSBadge(text: rating, color: IOSTheme.accent)
                                }
                                Spacer()
                                if let c = run.confidence {
                                    Text(String(format: "%.0f%%", c <= 1.0 ? c * 100 : c))
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.textSecondary)
                                }
                            }
                            if let decision = run.finalDecision, !decision.isEmpty {
                                Text(decision)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                                    .lineLimit(3)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
            .iosCard()
        }
    }

    // MARK: - News

    @ViewBuilder
    private var newsContent: some View {
        HStack {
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
            }
            .buttonStyle(.iosSecondary(tint: IOSTheme.accent))
            Spacer()
        }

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
                    HStack {
                        Text(block.headline)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        IOSBadge(text: block.marketTone.uppercased(), color: IOSTheme.accent)
                    }
                    HStack(spacing: IOSSpacing.md) {
                        Text("↑ \(block.bullishCount)")
                            .font(IOSTheme.mono)
                            .foregroundStyle(env.gainUpColor)
                        Text("↓ \(block.bearishCount)")
                            .font(IOSTheme.mono)
                            .foregroundStyle(env.gainDownColor)
                        Spacer()
                        Text("\(block.totalAnalyzed)")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    ForEach(block.bullets) { bullet in
                        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                            HStack {
                                Text(bullet.theme)
                                    .font(IOSTheme.bodyStrong)
                                    .foregroundStyle(IOSTheme.accent)
                                Spacer()
                                Text(bullet.sentiment)
                                    .font(IOSTheme.monoLabel)
                                    .foregroundStyle(bullet.sentiment.lowercased() == "bullish" ? env.gainUpColor : (bullet.sentiment.lowercased() == "bearish" ? env.gainDownColor : IOSTheme.textSecondary))
                            }
                            Text(bullet.summary)
                                .font(IOSTheme.bodyText)
                                .foregroundStyle(IOSTheme.text)
                                .fixedSize(horizontal: false, vertical: true)
                            if !bullet.symbols.isEmpty {
                                HStack(spacing: IOSSpacing.xs) {
                                    ForEach(bullet.symbols.prefix(5), id: \.self) { sym in
                                        Button {
                                            env.inspectSymbol(sym)
                                        } label: {
                                            Text(sym)
                                                .font(IOSTheme.monoLabel)
                                                .foregroundStyle(IOSTheme.accent)
                                                .padding(.horizontal, IOSSpacing.xs)
                                                .frame(minHeight: 44)
                                                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                            }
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
                            .foregroundStyle(IOSTheme.accent)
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
                    if !item.tickers.isEmpty {
                        HStack(spacing: IOSSpacing.xs) {
                            ForEach(item.tickers.prefix(6), id: \.self) { ticker in
                                Button {
                                    env.inspectSymbol(ticker)
                                } label: {
                                    Text(ticker)
                                        .font(IOSTheme.monoLabel)
                                        .foregroundStyle(IOSTheme.accent)
                                        .frame(minHeight: 44)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    if let takeaway = item.aiTakeaway, !takeaway.isEmpty {
                        Text(takeaway)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .iosCard()
            }
        }
    }

    // MARK: - Radar / Scanner

    @ViewBuilder
    private var radarContent: some View {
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
            HStack {
                if vm.actionBusy { ProgressView().tint(IOSTheme.onAccent) }
                Text(L10n.IOS.runScan)
            }
        }
        .buttonStyle(.iosPrimary)
        .disabled(vm.actionBusy)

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

        if let snap = vm.scannerSnapshot {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                IOSSectionLabel(text: L10n.IOS.breadth)
                HStack(spacing: IOSSpacing.md) {
                    VStack(alignment: .leading) {
                        Text("\(snap.breadth?.advancers ?? 0)")
                            .font(IOSTheme.monoMetric)
                            .foregroundStyle(env.gainUpColor)
                        Text(L10n.zh("上涨", en: "Advancing"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    VStack(alignment: .leading) {
                        Text("\(snap.breadth?.decliners ?? 0)")
                            .font(IOSTheme.monoMetric)
                            .foregroundStyle(env.gainDownColor)
                        Text(L10n.zh("下跌", en: "Declining"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    Spacer()
                    if let ratio = snap.breadth?.advanceRatioPct {
                        Text(String(format: "%.1f%%", ratio))
                            .font(IOSTheme.monoMetric)
                            .foregroundStyle(IOSTheme.accent)
                    }
                }
            }
            .iosCard()

            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                IOSSectionLabel(text: L10n.IOS.scannerSnapshot)
                if snap.items.isEmpty {
                    if vm.sectionErrors["scanner"] == nil {
                        Text(L10n.IOS.emptyRadarTitle)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                } else {
                    ForEach(snap.items.prefix(20)) { item in
                        Button {
                            env.inspectSymbol(item.symbol, entryPrice: item.effectivePrice)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                                    Text(item.symbol)
                                        .font(IOSTheme.bodyStrong)
                                        .foregroundStyle(IOSTheme.text)
                                    Text(item.sectorDisplayName)
                                        .font(IOSTheme.captionText)
                                        .foregroundStyle(IOSTheme.textMuted)
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: IOSSpacing.xxs) {
                                    Text(IOSTheme.formatPrice(item.effectivePrice))
                                        .font(IOSTheme.mono)
                                        .foregroundStyle(IOSTheme.text)
                                    PnLText(
                                        value: item.effectiveChangePct,
                                        color: env.gainColor(for: item.effectiveChangePct),
                                        format: .percent,
                                        font: IOSTheme.monoLabel
                                    )
                                }
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        if item.id != snap.items.prefix(20).last?.id {
                            IOSHairlineDivider()
                        }
                    }
                }
            }
            .iosCard()
        }

        if !vm.scanHits.isEmpty {
            VStack(alignment: .leading, spacing: IOSSpacing.sm) {
                IOSSectionLabel(text: L10n.zh("扫描命中", en: "Scan Hits"))
                ForEach(vm.scanHits) { hit in
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        HStack {
                            Button {
                                env.inspectSymbol(hit.symbol, entryPrice: hit.effectivePrice)
                            } label: {
                                Text(hit.symbol)
                                    .font(IOSTheme.cardTitle)
                                    .foregroundStyle(IOSTheme.text)
                            }
                            .buttonStyle(.plain)
                            if let score = hit.score {
                                IOSBadge(text: String(format: "%.0f", score), color: IOSTheme.accent)
                            }
                            Spacer()
                            if let pct = hit.changePct24h {
                                PnLText(value: pct, color: env.gainColor(for: pct), format: .percent, font: IOSTheme.mono)
                            }
                        }
                        Text(hit.displaySummary)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                        if !hit.tags.isEmpty {
                            HStack(spacing: IOSSpacing.xxs) {
                                ForEach(hit.tags.prefix(4), id: \.self) { tag in
                                    IOSBadge(text: tag, color: IOSTheme.info)
                                }
                            }
                        }
                        if let sid = hit.signalId, !sid.isEmpty {
                            Button {
                                env.navigate(to: .signalDetail(sid))
                            } label: {
                                Text(L10n.IOS.signalDetail)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.accent)
                                    .frame(minHeight: 44)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .iosCard()
                }
            }
        }

        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            IOSSectionLabel(text: L10n.IOS.manipulationRadar)
            let cases = vm.radar?.activeCases ?? []
            if cases.isEmpty {
                if vm.sectionErrors["radar"] == nil && vm.hasLoadedOnce {
                    Text(L10n.IOS.emptyRadarTitle)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .iosCard()
                }
            } else {
                ForEach(cases.prefix(20)) { item in
                    Button {
                        env.inspectSymbol(item.symbol)
                    } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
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
                    .font(IOSTheme.bodyStrong)
                    .foregroundStyle(IOSTheme.onAccent)
                    .padding(.horizontal, IOSSpacing.sm)
                    .frame(minHeight: 44)
                    .background(IOSTheme.accent, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("new-alert-button")
        }

        if let actionError = vm.actionError, !actionError.isEmpty {
            IOSStatusBanner(message: actionError, kind: .error, onDismiss: { vm.actionError = nil })
        }
        if let status = vm.statusMessage, !status.isEmpty {
            IOSStatusBanner(message: status, kind: .success, onDismiss: { vm.statusMessage = nil })
        }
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
            HStack(spacing: IOSSpacing.xs) {
                Text(rule.symbol)
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.text)
                IOSBadge(text: cond.label, color: IOSTheme.accent)
                Spacer()
                if busy {
                    ProgressView().controlSize(.small).tint(IOSTheme.accent)
                }
            }

            HStack {
                Text(cond.formattedThreshold(rule.threshold))
                    .font(IOSTheme.monoMetric)
                    .foregroundStyle(IOSTheme.text)
                Spacer()
                Text("\(L10n.IOS.cooldownMinutes): \(rule.cooldownMinutes)")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            if !rule.note.isEmpty {
                Text(rule.note)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            if let lastVal = rule.lastObservedValue {
                Text("\(L10n.zh("最近观测", en: "Last observed")) \(IOSTheme.formatPrice(lastVal))")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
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
                    HStack(spacing: IOSSpacing.xxs) {
                        Image(systemName: rule.enabled ? "bell.fill" : "bell.slash")
                        Text(rule.enabled ? L10n.IOS.enabled : L10n.IOS.disabled)
                            .font(IOSTheme.bodyStrong)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(IOSTheme.surfaceElevated, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    .foregroundStyle(rule.enabled ? IOSTheme.accent : IOSTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .disabled(busy)
                .accessibilityIdentifier("toggle-alert-\(rule.id)")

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
                        .font(IOSTheme.bodyStrong)
                        .frame(minHeight: 44)
                }
                .buttonStyle(.iosDestructive)
                .disabled(busy)
                .accessibilityIdentifier("delete-alert-\(rule.id)")
            }
        }
        .iosCard()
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

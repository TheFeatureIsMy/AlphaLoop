import SwiftUI

/// Refined Opportunities & Chronological AI News Timeline (机会):
/// Clean editorial typography, native iOS 26 navigation toolbar & segmented picker,
/// matte surfaces separated by hairlines, zero noisy eyebrows or nested glass blobs.
struct IOSOpportunitiesView: View {
    @Bindable var env: IOSAppEnvironment

    @State private var signals: [IOSMobileSignalItem] = []
    @State private var radar: IOSRadarOverviewResponse?
    @State private var researchRuns: [IOSMobileResearchRun] = []
    @State private var newsDigest: IOSHotspotsAIDigestResponse?

    @State private var isLoading = false
    @State private var discovering = false
    @State private var sendingDigest = false
    @State private var feedbackMsg: String?
    @State private var errorMsg: String?

    private var api: IOSMobileAPI { IOSMobileAPI(client: env.client) }

    var body: some View {
        NavigationStack {
            ZStack {
                IOSTheme.backgroundView(modeAccent: env.accountMode.accentColor)
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        Picker("视图", selection: $env.opportunitiesSegment) {
                            Text("跟单机会").tag(0)
                            Text("快讯时间线").tag(1)
                        }
                        .pickerStyle(.segmented)
                        .onChange(of: env.opportunitiesSegment) { _, _ in
                            IOSHaptics.selection()
                        }

                        if let feedbackMsg {
                            Text(feedbackMsg)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 12)
                        }
                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 12)
                        }

                        if env.opportunitiesSegment == 0 {
                            opportunitiesFeedSection
                        } else {
                            aiNewsTimelineSection
                        }
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .padding(.bottom, 100)
                }
                .refreshable {
                    IOSHaptics.lightTap()
                    await loadAll()
                }
            }
            .navigationTitle("机会")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await triggerAutoDiscover() }
                    } label: {
                        if discovering {
                            ProgressView().scaleEffect(0.8)
                        } else {
                            Text("全市场扫描")
                                .font(.system(size: 13, weight: .semibold))
                        }
                    }
                    .disabled(discovering)
                }
            }
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
        }
    }

    // MARK: - Sub-View A: Opportunities Feed

    private var opportunitiesFeedSection: some View {
        VStack(alignment: .leading, spacing: 16) {
            aShareDigestRow

            if let cases = radar?.activeCases, !cases.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    Text("操盘异动探测")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                    ForEach(cases.prefix(5)) { item in
                        radarOpportunityCard(item)
                    }
                }
            }

            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("量化机会流")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                    Spacer()
                    if isLoading {
                        ProgressView().scaleEffect(0.75)
                    }
                }

                if signals.isEmpty && !isLoading {
                    Text("暂无待决策机会，轻点右上角「全市场扫描」立即拉取 Crypto、美股、港股与 A 股最新动量信号。")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .iosCard(padding: 16)
                } else {
                    ForEach(signals.prefix(12)) { sig in
                        signalOpportunityCard(sig)
                    }
                }
            }

            if !researchRuns.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    Text("AI 多智体研报")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                    VStack(spacing: 0) {
                        ForEach(Array(researchRuns.prefix(4).enumerated()), id: \.element.id) { idx, run in
                            researchRow(run)
                            if idx < min(researchRuns.count, 4) - 1 {
                                IOSHairlineDivider()
                            }
                        }
                    }
                    .padding(.horizontal, 16)
                    .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
                }
            }
        }
    }

    private var aShareDigestRow: some View {
        HStack(spacing: 12) {
            ALVectorIcon(kind: .orderTicket, size: 18, color: IOSTheme.accent)
            VStack(alignment: .leading, spacing: 2) {
                Text("A 股盘前挂单清单（09:15）")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                Text("核算整百股手数与限价止损并推送至通知渠道")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
            Button(sendingDigest ? "推送中" : "推送") {
                Task { await triggerAShareDigest() }
            }
            .font(.system(size: 12.5, weight: .semibold))
            .foregroundStyle(IOSTheme.accent)
            .disabled(sendingDigest)
        }
        .iosCard(padding: 14)
    }

    private func radarOpportunityCard(_ item: IOSRadarCaseSummary) -> some View {
        let confPct = Int((item.confidence * 100).rounded())
        let mkt = IOSAppEnvironment.inferMarket(for: item.symbol)
        let isShort = (item.tradingSignalAction ?? "").lowercased().contains("short")
            || item.lifecycleStage.lowercased() == "distribute"
        let side = (mkt == "a_share" && isShort) ? "buy" : (isShort ? "sell" : "buy")
        let thesis = "操盘雷达捕获 \(item.manipulationType)（\(item.lifecycleStage.uppercased()) 阶段），综合置信度 \(confPct)%，建议按风控仓位顺势应对。"

        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Button {
                    env.inspectSymbol(item.symbol)
                } label: {
                    HStack(spacing: 8) {
                        Text(item.symbol)
                            .font(.system(size: 16, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.platinum)
                        ObsidianPill(text: side == "buy" ? "做多" : "做空", color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                        ObsidianPill(text: marketBadge(mkt), color: IOSTheme.warning)
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                Text("置信度 \(confPct)%")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.accent)
            }

            Text(thesis)
                .font(.system(size: 13.5))
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)

            Text("失效条件：结构反转或有效跌破止损线即退出")
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textMuted)

            Button {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: nil,
                        symbol: item.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: "操盘探测 · \(item.manipulationType)",
                        confidencePct: confPct,
                        thesis: thesis,
                        evidenceTags: ["阶段 \(item.lifecycleStage.uppercased())", "五维雷达", "置信度 \(confPct)%"],
                        invalidationNote: "有效跌破止损线即逻辑失效。",
                        referencePrice: nil,
                        stopLoss: nil,
                        takeProfit: nil
                    )
                )
            } label: {
                followCTALabel(market: mkt)
            }
            .buttonStyle(.plain)
        }
        .iosCard(padding: 16)
    }

    private func signalOpportunityCard(_ sig: IOSMobileSignalItem) -> some View {
        let mkt = IOSAppEnvironment.inferMarket(for: sig.symbol)
        let isShort = sig.direction.lowercased() == "short" || sig.direction.lowercased() == "sell"
        let side = (mkt == "a_share" && isShort) ? "buy" : (isShort ? "sell" : "buy")
        let confPct = Int(((sig.confidence ?? ((sig.score ?? 72) / 100.0)) * 100).rounded())
        let thesis = (sig.thesis?.isEmpty == false ? sig.thesis! : "多因子量化模型触发 \(sig.direction.uppercased()) 信号（\(sig.timeframe ?? "1d")），动量与量能结构共振。")

        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Button {
                    env.inspectSymbol(sig.symbol)
                } label: {
                    HStack(spacing: 8) {
                        Text(sig.symbol)
                            .font(.system(size: 16, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.platinum)
                        ObsidianPill(text: side == "buy" ? "做多" : "做空", color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                        ObsidianPill(text: marketBadge(mkt), color: IOSTheme.info)
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                if let score = sig.score {
                    Text(String(format: "%.0f 分", score))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.bull)
                }
            }

            Text(thesis)
                .font(.system(size: 13.5))
                .foregroundStyle(IOSTheme.text)
                .fixedSize(horizontal: false, vertical: true)

            Button {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: sig.id,
                        symbol: sig.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: sig.sourceType ?? "量化机会",
                        confidencePct: min(99, max(50, confPct)),
                        thesis: thesis,
                        evidenceTags: ["周期 \(sig.timeframe ?? "1d")", "置信度 \(confPct)%"],
                        invalidationNote: "有效跌破止损线逻辑证伪即硬止损。",
                        referencePrice: nil,
                        stopLoss: nil,
                        takeProfit: nil
                    )
                )
            } label: {
                followCTALabel(market: mkt)
            }
            .buttonStyle(.plain)
        }
        .iosCard(padding: 16)
    }

    private func researchRow(_ run: IOSMobileResearchRun) -> some View {
        let mkt = IOSAppEnvironment.inferMarket(for: run.symbol)
        let rating = (run.rating ?? run.finalDecision ?? "HOLD").uppercased()
        let side = rating.contains("SELL") || rating.contains("SHORT") ? "sell" : "buy"
        let thesis = "AI V5 多智体研判（#\(run.id)）给出 \(rating) 评级。"

        return HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(run.symbol)
                        .font(.system(size: 14.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(IOSTheme.platinum)
                    ObsidianPill(text: rating, color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                }
                Text(thesis)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
            Button("跟单") {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: nil,
                        symbol: run.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: "AI 研报 #\(run.id)",
                        confidencePct: 82,
                        thesis: thesis,
                        evidenceTags: ["多智体共识", "评级 \(rating)"],
                        invalidationNote: "基本面催化失效或跌破支撑位止损。",
                        referencePrice: nil,
                        stopLoss: nil,
                        takeProfit: nil
                    )
                )
            }
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(env.accountMode.accentColor)
        }
        .padding(.vertical, 13)
    }

    private func followCTALabel(market: String) -> some View {
        let isAShareLive = (market == "a_share" && env.accountMode == .live)
        let title: String
        if isAShareLive {
            title = "生成 A 股挂单指令"
        } else if market == "us_stock" {
            title = "跟单 · 调节美股融资与止盈止损"
        } else if market == "crypto" {
            title = "跟单 · 调节合约倍数与止盈止损"
        } else {
            title = "跟单 · 调节仓位与止盈止损"
        }

        return Text(title)
            .font(.system(size: 13.5, weight: .semibold))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 11)
            .background(
                isAShareLive ? IOSTheme.accent.opacity(0.16) : env.accountMode.accentColor,
                in: RoundedRectangle(cornerRadius: 11, style: .continuous)
            )
            .foregroundStyle(isAShareLive ? IOSTheme.accent : IOSTheme.onAccent)
    }

    // MARK: - Sub-View B: Editorial Chronological News Timeline + AI Agent Digest

    private var aiNewsTimelineSection: some View {
        VStack(alignment: .leading, spacing: 18) {
            if let digest = newsDigest?.digest {
                aiExecutiveDigestCard(digest)
            } else if isLoading {
                ProgressView("AI 情报官正在汇总快讯…")
                    .frame(maxWidth: .infinity, minHeight: 100)
            }

            VStack(alignment: .leading, spacing: 14) {
                Text("实时时间线")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)

                let items = newsDigest?.timeline ?? []
                if items.isEmpty && !isLoading {
                    Text("当前暂无快讯条目，下拉可重新拉取实时资讯。")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .iosCard(padding: 16)
                } else {
                    VStack(spacing: 0) {
                        ForEach(Array(items.enumerated()), id: \.element.id) { idx, item in
                            newsTimelineRow(item, isLast: idx == items.count - 1)
                        }
                    }
                    .padding(16)
                    .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(IOSTheme.border, lineWidth: 0.6))
                }
            }
        }
    }

    private func aiExecutiveDigestCard(_ digest: IOSNewsDigestBlock) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                HStack(spacing: 6) {
                    ALVectorIcon(kind: .starIntel, size: 15, color: IOSTheme.info)
                    Text("AI 情报官整理")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(IOSTheme.platinum)
                }
                Spacer()
                ObsidianPill(
                    text: "多 \(digest.bullishCount) · 空 \(digest.bearishCount)",
                    color: digest.marketTone == "bullish" ? IOSTheme.bull : (digest.marketTone == "bearish" ? IOSTheme.bear : IOSTheme.info)
                )
            }

            Text(digest.headline)
                .font(.system(size: 13.5, weight: .medium))
                .foregroundStyle(IOSTheme.text)

            IOSHairlineDivider()

            VStack(alignment: .leading, spacing: 10) {
                ForEach(digest.bullets) { bullet in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(bullet.theme)
                                .font(.system(size: 12.5, weight: .semibold))
                                .foregroundStyle(IOSTheme.info)
                            Spacer()
                            if let sym = bullet.symbols.first {
                                Button(sym) {
                                    env.inspectSymbol(sym.contains("/") || sym.contains(".") ? sym : "\(sym)/USDT")
                                }
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.accent)
                            }
                        }
                        Text(bullet.summary)
                            .font(.system(size: 12.5))
                            .foregroundStyle(IOSTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .iosCard(accentBorder: IOSTheme.info.opacity(0.35), padding: 16)
    }

    private func newsTimelineRow(_ item: IOSNewsTimelineItem, isLast: Bool) -> some View {
        let dotColor: Color = {
            switch item.sentimentLabel.lowercased() {
            case "positive": return IOSTheme.bull
            case "negative": return IOSTheme.bear
            default: return IOSTheme.textMuted
            }
        }()

        return HStack(alignment: .top, spacing: 12) {
            VStack(spacing: 5) {
                Text(formatShortTime(item.publishedAt))
                    .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                Circle()
                    .fill(dotColor)
                    .frame(width: 7, height: 7)
                if !isLast {
                    Rectangle()
                        .fill(IOSTheme.hairline)
                        .frame(width: 1)
                        .frame(maxHeight: .infinity)
                }
            }
            .frame(width: 38)

            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("\(marketBadge(item.market ?? "crypto")) · \(item.author)")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(IOSTheme.textMuted)
                        .lineLimit(1)
                    Spacer()
                    if let firstTicker = item.tickers.first {
                        Button("\(firstTicker) 跟单") {
                            let normalized = firstTicker.contains("/") || firstTicker.contains(".") ? firstTicker : (item.market == "us_stock" ? firstTicker : "\(firstTicker)/USDT")
                            env.openQuickFollow(
                                symbol: normalized,
                                side: item.sentimentLabel.lowercased() == "negative" ? "sell" : "buy",
                                thesis: "来自快讯催化：\(item.title)"
                            )
                        }
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(IOSTheme.accent)
                    }
                }

                Text(item.title)
                    .font(.system(size: 13.5, weight: .medium))
                    .foregroundStyle(IOSTheme.text)
                    .fixedSize(horizontal: false, vertical: true)

                if let takeaway = item.aiTakeaway, !takeaway.isEmpty {
                    Text("AI 解读：\(takeaway)")
                        .font(.system(size: 12))
                        .foregroundStyle(IOSTheme.info.opacity(0.9))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.bottom, isLast ? 0 : 18)
        }
    }

    // MARK: - Helpers & Actions

    private func marketBadge(_ raw: String) -> String {
        switch raw.lowercased() {
        case "a_share": return "A股"
        case "us_stock": return "美股"
        case "hk_stock": return "港股"
        case "macro": return "宏观"
        default: return "Crypto"
        }
    }

    private func formatShortTime(_ iso: String) -> String {
        if let tIdx = iso.firstIndex(of: "T") {
            let afterT = iso[iso.index(after: tIdx)...]
            return String(afterT.prefix(5))
        }
        return String(iso.suffix(5))
    }

    private func loadAll() async {
        isLoading = true
        errorMsg = nil
        async let sigTask = try? api.getSignals(limit: 25)
        async let radarTask = try? api.getManipulationRadar()
        async let resTask = try? api.getResearchRuns(limit: 10)
        async let newsTask = try? api.getHotspotsAIDigest(limit: 25)

        if let s = await sigTask {
            signals = s
            env.unreadSignalsCount = s.filter {
                let st = $0.status.lowercased()
                return st == "pending" || st == "active" || st == "new"
            }.count
        }
        if let r = await radarTask { radar = r }
        if let rr = await resTask { researchRuns = rr }
        if let nd = await newsTask { newsDigest = nd }
        isLoading = false
    }

    private func triggerAutoDiscover() async {
        discovering = true
        errorMsg = nil
        feedbackMsg = nil
        IOSHaptics.mediumTap()
        do {
            let res = try await api.autoDiscoverOpportunities(market: "all", openPaper: false)
            feedbackMsg = "全市场扫描完成：发现 \(res.createdCount ?? 0) 条新机会"
            IOSHaptics.orderSuccess()
            await loadAll()
        } catch {
            errorMsg = "扫描失败：\(error.localizedDescription)"
        }
        discovering = false
    }

    private func triggerAShareDigest() async {
        sendingDigest = true
        errorMsg = nil
        feedbackMsg = nil
        IOSHaptics.lightTap()
        do {
            _ = try await api.sendDailyOrderDigest(hours: 24)
            feedbackMsg = "已发送今日 A 股盘前挂单清单"
            IOSHaptics.orderSuccess()
        } catch {
            errorMsg = "推送失败：\(error.localizedDescription)"
        }
        sendingDigest = false
    }
}

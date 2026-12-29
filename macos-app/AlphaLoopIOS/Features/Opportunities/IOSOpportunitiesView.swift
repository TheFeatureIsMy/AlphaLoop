import SwiftUI

/// Quant Opportunities Feed & Chronological AI-Curated News Timeline (机会与快讯):
/// Replaces retail manual order pads. Every trade originates from Manipulation Radar,
/// AI Multi-Agent Research, Market Scanner, or Signal Queue — paired with a real-time
/// chronological News Wire synthesized by the AI Intel Agent.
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
                    VStack(alignment: .leading, spacing: 13) {
                        headerRow
                        subSegmentBar

                        if let feedbackMsg {
                            Text(feedbackMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bull)
                                .iosCard(accentBorder: IOSTheme.bull.opacity(0.45), padding: 11)
                        }
                        if let errorMsg {
                            Text(errorMsg)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.bear)
                                .iosCard(accentBorder: IOSTheme.bear.opacity(0.45), padding: 11)
                        }

                        if env.opportunitiesSegment == 0 {
                            opportunitiesFeedSection
                        } else {
                            aiNewsTimelineSection
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 96)
                }
                .refreshable {
                    IOSHaptics.lightTap()
                    await loadAll()
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .task(id: "\(env.apiBaseURL.absoluteString)-\(env.accountMode.rawValue)") {
                await loadAll()
            }
        }
    }

    // MARK: - Header & Segmented Switcher

    private var headerRow: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                IOSSectionLabel(text: "OPPORTUNITIES & AI NEWS WIRE")
                Text("机会")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
            }
            Spacer()
            Button {
                Task { await triggerAutoDiscover() }
            } label: {
                HStack(spacing: 5) {
                    if discovering {
                        ProgressView().scaleEffect(0.7).tint(env.accountMode.accentColor)
                    } else {
                        ALVectorIcon(kind: .radarSweep, size: 13, color: env.accountMode.accentColor)
                    }
                    Text(discovering ? "扫描中…" : "全市场扫描")
                        .font(.system(size: 11.5, weight: .bold))
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .foregroundStyle(env.accountMode.accentColor)
                .liquidGlassCapsule(tint: env.accountMode.accentColor, interactive: true)
            }
            .buttonStyle(.plain)
            .disabled(discovering)
        }
    }

    private var subSegmentBar: some View {
        HStack(spacing: 5) {
            segmentPill(
                index: 0,
                icon: .reticle,
                title: "跟单机会 (\(signals.count + (radar?.activeCases.count ?? 0)))"
            )
            segmentPill(
                index: 1,
                icon: .newsWire,
                title: "快讯时间线 · AI"
            )
        }
        .padding(4)
        .background(Color.white.opacity(0.06))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.white.opacity(0.14), lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: 14))
    }

    private func segmentPill(index: Int, icon: ALIconKind, title: String) -> some View {
        let selected = env.opportunitiesSegment == index
        return Button {
            IOSHaptics.selection()
            withAnimation(.snappy(duration: 0.22)) {
                env.opportunitiesSegment = index
            }
        } label: {
            HStack(spacing: 5) {
                ALVectorIcon(kind: icon, size: 12.5, color: selected ? IOSTheme.platinum : IOSTheme.textSecondary)
                Text(title)
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(selected ? IOSTheme.platinum : IOSTheme.textSecondary)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
            .background(selected ? Color.white.opacity(0.14) : Color.clear)
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
    }

    // MARK: - Sub-View A: Opportunities Feed (Manipulation + Signals + AI Research + A-Share Digest)

    private var opportunitiesFeedSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            aShareDigestBanner

            if let cases = radar?.activeCases, !cases.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        ALVectorIcon(kind: .radarSweep, size: 14, color: IOSTheme.warning)
                        IOSSectionLabel(text: "Manipulation Radar · 操盘异动上车")
                        Spacer()
                        ObsidianPill(text: "\(cases.count) 探测", color: IOSTheme.warning)
                    }
                    ForEach(cases.prefix(6)) { item in
                        radarOpportunityCard(item)
                    }
                }
            }

            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    ALVectorIcon(kind: .starIntel, size: 14, color: IOSTheme.accent)
                    IOSSectionLabel(text: "Quant Signal Opportunities · 量化机会流")
                    Spacer()
                    if isLoading {
                        ProgressView().scaleEffect(0.75).tint(IOSTheme.accent)
                    }
                }

                if signals.isEmpty && !isLoading {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("暂无待决策机会信号，点击右上角「全市场扫描」立即探测 Crypto / 美股 / 港股 / A 股动量机会。")
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                    .iosCard(padding: 13)
                } else {
                    ForEach(signals.prefix(15)) { sig in
                        signalOpportunityCard(sig)
                    }
                }
            }

            if !researchRuns.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    IOSSectionLabel(text: "AI Multi-Agent Research Briefs")
                    ForEach(researchRuns.prefix(5)) { run in
                        researchOpportunityCard(run)
                    }
                }
            }
        }
    }

    private var aShareDigestBanner: some View {
        HStack(spacing: 10) {
            ALVectorIcon(kind: .orderTicket, size: 20, color: IOSTheme.accent)
            VStack(alignment: .leading, spacing: 2) {
                Text("A 股每日盘前挂单清单（09:15）")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(IOSTheme.text)
                Text("自动核算 T+1 整百股手数与限价止损，一键发送至通知通道")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
            Button {
                Task { await triggerAShareDigest() }
            } label: {
                Text(sendingDigest ? "推送中…" : "推送清单")
                    .font(.system(size: 11, weight: .bold))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(IOSTheme.accent.opacity(0.22))
                    .foregroundStyle(IOSTheme.accent)
                    .clipShape(Capsule())
            }
            .buttonStyle(.plain)
            .disabled(sendingDigest)
        }
        .iosCard(accentBorder: IOSTheme.accent.opacity(0.45), padding: 12)
    }

    private func radarOpportunityCard(_ item: IOSRadarCaseSummary) -> some View {
        let confPct = Int((item.confidence * 100).rounded())
        let mkt = IOSAppEnvironment.inferMarket(for: item.symbol)
        let isShort = (item.tradingSignalAction ?? "").lowercased().contains("short")
            || item.lifecycleStage.lowercased() == "distribute"
        let side = (mkt == "a_share" && isShort) ? "buy" : (isShort ? "sell" : "buy")
        let thesis = "操盘雷达识别到 \(item.manipulationType)（阶段：\(item.lifecycleStage.uppercased())），综合置信度 \(confPct)%，建议按 1.0R 风控仓位顺势应对。"

        return VStack(alignment: .leading, spacing: 9) {
            HStack {
                ObsidianPill(text: "操盘探测 · \(marketBadge(mkt))", color: IOSTheme.warning)
                Spacer()
                Text("CONF \(confPct)%")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.accent)
            }

            HStack(alignment: .firstTextBaseline) {
                Button {
                    env.inspectSymbol(item.symbol)
                } label: {
                    HStack(spacing: 6) {
                        Text(item.symbol)
                            .font(.system(size: 16, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.platinum)
                        ObsidianPill(text: side == "buy" ? "做多" : "做空", color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                Button("K 线") { env.inspectSymbol(item.symbol) }
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            VStack(alignment: .leading, spacing: 4) {
                Text("触发依据：\(thesis)")
                    .font(.system(size: 12))
                    .foregroundStyle(IOSTheme.text)
                Text("失效条件：若突破结构被反向吞没或触及预设止损线则逻辑失效。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.bear.opacity(0.9))
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.black.opacity(0.32))
            .clipShape(RoundedRectangle(cornerRadius: 10))

            Button {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: nil,
                        symbol: item.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: "操盘异动探测 · \(item.manipulationType)",
                        confidencePct: confPct,
                        thesis: thesis,
                        evidenceTags: ["操盘周期 \(item.lifecycleStage.uppercased())", "五维雷达校验", "置信度 \(confPct)%"],
                        invalidationNote: "跌破/突破止损保护位即刻退出，不扛单。",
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
        .iosCard(accentBorder: IOSTheme.warning.opacity(0.35), padding: 13)
    }

    private func signalOpportunityCard(_ sig: IOSMobileSignalItem) -> some View {
        let mkt = IOSAppEnvironment.inferMarket(for: sig.symbol)
        let isShort = sig.direction.lowercased() == "short" || sig.direction.lowercased() == "sell"
        let side = (mkt == "a_share" && isShort) ? "buy" : (isShort ? "sell" : "buy")
        let confPct = Int(((sig.confidence ?? ((sig.score ?? 72) / 100.0)) * 100).rounded())
        let thesis = (sig.thesis?.isEmpty == false ? sig.thesis! : "多因子量化模型触发 \(sig.direction.uppercased()) 信号（周期 \(sig.timeframe ?? "1d")），符合当前动量与量能共振条件。")

        return VStack(alignment: .leading, spacing: 9) {
            HStack {
                ObsidianPill(text: "\(sig.sourceType?.uppercased() ?? "QUANT") · \(marketBadge(mkt))", color: IOSTheme.info)
                Spacer()
                if let score = sig.score {
                    Text(String(format: "SCORE %.0f", score))
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.bull)
                }
            }

            HStack {
                Button {
                    env.inspectSymbol(sig.symbol)
                } label: {
                    HStack(spacing: 6) {
                        Text(sig.symbol)
                            .font(.system(size: 16, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.platinum)
                        ObsidianPill(text: side == "buy" ? "做多" : "做空", color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                Button("K 线") { env.inspectSymbol(sig.symbol) }
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textSecondary)
            }

            VStack(alignment: .leading, spacing: 4) {
                Text("为什么值得跟单：\(thesis)")
                    .font(.system(size: 12))
                    .foregroundStyle(IOSTheme.text)
                Text("失效条件：触及止损保护位或趋势结构反转时自动平仓 / 推送卖出挂单。")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textMuted)
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.black.opacity(0.32))
            .clipShape(RoundedRectangle(cornerRadius: 10))

            Button {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: sig.id,
                        symbol: sig.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: sig.sourceType ?? "量化机会信号",
                        confidencePct: min(99, max(50, confPct)),
                        thesis: thesis,
                        evidenceTags: ["周期 \(sig.timeframe ?? "1d")", "状态 \(sig.status.uppercased())", "置信度 \(confPct)%"],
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
        .iosCard(padding: 13)
    }

    private func researchOpportunityCard(_ run: IOSMobileResearchRun) -> some View {
        let mkt = IOSAppEnvironment.inferMarket(for: run.symbol)
        let rating = (run.rating ?? run.finalDecision ?? "HOLD").uppercased()
        let side = rating.contains("SELL") || rating.contains("SHORT") ? "sell" : "buy"
        let thesis = "AI V5 多智体深度研判（#\(run.id)）给出 \(rating) 评级，已完成宏观、技术面与情绪多维交叉验证。"

        return HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(run.symbol)
                        .font(.system(size: 14, weight: .bold, design: .monospaced))
                        .foregroundStyle(IOSTheme.text)
                    ObsidianPill(text: rating, color: side == "buy" ? IOSTheme.bull : IOSTheme.bear)
                }
                Text(thesis)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .lineLimit(2)
            }
            Spacer()
            Button("跟单") {
                env.openFollowOpportunity(
                    IOSFollowDraft(
                        signalId: nil,
                        symbol: run.symbol,
                        side: side,
                        market: mkt,
                        sourceTag: "AI V5 多智体研报 #\(run.id)",
                        confidencePct: 82,
                        thesis: thesis,
                        evidenceTags: ["AI 多智体共识", "评级 \(rating)"],
                        invalidationNote: "基本面催化失效或跌破关键支撑位止损。",
                        referencePrice: nil,
                        stopLoss: nil,
                        takeProfit: nil
                    )
                )
            }
            .font(.system(size: 12, weight: .bold))
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(env.accountMode.accentColor.opacity(0.2))
            .foregroundStyle(env.accountMode.accentColor)
            .clipShape(Capsule())
        }
        .iosCard(padding: 12)
    }

    private func followCTALabel(market: String) -> some View {
        let isAShareLive = (market == "a_share" && env.accountMode == .live)
        let title: String
        if isAShareLive {
            title = "生成 A 股挂单指令 · 调手数/推送并跟踪"
        } else if market == "us_stock" {
            title = env.accountMode == .live ? "一键实盘跟单 · 美股 2x/4x 融资 & SL/TP" : "一键模拟跟单 · 美股融资 & SL/TP"
        } else if market == "crypto" {
            title = env.accountMode == .live ? "一键实盘跟单 · 合约倍数 & SL/TP" : "一键模拟跟单 · 合约倍数 & SL/TP"
        } else {
            title = env.accountMode == .live ? "一键跟单 · 调整仓位与止盈止损" : "一键模拟跟单 · 调整仓位与止盈止损"
        }

        return HStack(spacing: 6) {
            ALVectorIcon(
                kind: isAShareLive ? .orderTicket : .leverageBolt,
                size: 13,
                color: isAShareLive ? IOSTheme.accent : IOSTheme.onAccent
            )
            Text(title)
                .font(.system(size: 12.5, weight: .heavy))
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 10.5)
        .background(isAShareLive ? IOSTheme.accent.opacity(0.18) : env.accountMode.accentColor)
        .foregroundStyle(isAShareLive ? IOSTheme.accent : IOSTheme.onAccent)
        .overlay(
            RoundedRectangle(cornerRadius: 11)
                .stroke(isAShareLive ? IOSTheme.accent.opacity(0.55) : Color.clear, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 11))
    }

    // MARK: - Sub-View B: Chronological News Timeline + AI Agent Curated Digest

    private var aiNewsTimelineSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let digest = newsDigest?.digest {
                aiExecutiveDigestCard(digest)
            } else if isLoading {
                ProgressView("AI 情报官正在汇总实时快讯…")
                    .tint(IOSTheme.info)
                    .frame(maxWidth: .infinity, minHeight: 120)
            }

            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    IOSSectionLabel(text: "Chronological News Wire · 实时时间线")
                    Spacer()
                    Text("\(newsDigest?.timeline.count ?? 0) 条快讯")
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                }

                let items = newsDigest?.timeline ?? []
                if items.isEmpty && !isLoading {
                    Text("当前暂无外部快讯条目，下拉可重新拉取实时新闻与 X 异动流。")
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.textSecondary)
                } else {
                    ForEach(Array(items.enumerated()), id: \.element.id) { idx, item in
                        newsTimelineRow(item, isLast: idx == items.count - 1)
                    }
                }
            }
            .iosCard(padding: 13)
        }
    }

    private func aiExecutiveDigestCard(_ digest: IOSNewsDigestBlock) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                HStack(spacing: 6) {
                    ALVectorIcon(kind: .starIntel, size: 15, color: IOSTheme.info)
                    Text("AI 情报官 · 盘中总编摘要")
                        .font(.system(size: 13.5, weight: .heavy))
                        .foregroundStyle(IOSTheme.platinum)
                }
                Spacer()
                ObsidianPill(
                    text: "多 \(digest.bullishCount) / 空 \(digest.bearishCount)",
                    color: digest.marketTone == "bullish" ? IOSTheme.bull : (digest.marketTone == "bearish" ? IOSTheme.bear : IOSTheme.info)
                )
            }

            Text(digest.headline)
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(IOSTheme.info)

            ForEach(digest.bullets) { bullet in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(bullet.theme)
                            .font(.system(size: 11.5, weight: .bold))
                            .foregroundStyle(IOSTheme.platinum)
                        Spacer()
                        if !bullet.symbols.isEmpty {
                            HStack(spacing: 4) {
                                ForEach(bullet.symbols.prefix(2), id: \.self) { sym in
                                    Button(sym) {
                                        env.inspectSymbol(sym.contains("/") || sym.contains(".") ? sym : "\(sym)/USDT")
                                    }
                                    .font(.system(size: 10, weight: .bold, design: .monospaced))
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(IOSTheme.info.opacity(0.18))
                                    .foregroundStyle(IOSTheme.info)
                                    .clipShape(Capsule())
                                }
                            }
                        }
                    }
                    Text(bullet.summary)
                        .font(.system(size: 11.5))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .padding(9)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.black.opacity(0.28))
                .clipShape(RoundedRectangle(cornerRadius: 10))
            }
        }
        .iosCard(accentBorder: IOSTheme.info.opacity(0.45), padding: 13)
    }

    private func newsTimelineRow(_ item: IOSNewsTimelineItem, isLast: Bool) -> some View {
        let dotColor: Color = {
            switch item.sentimentLabel.lowercased() {
            case "positive": return IOSTheme.bull
            case "negative": return IOSTheme.bear
            default: return IOSTheme.accent
            }
        }()

        return HStack(alignment: .top, spacing: 10) {
            VStack(spacing: 4) {
                Text(formatShortTime(item.publishedAt))
                    .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                    .foregroundStyle(IOSTheme.textMuted)
                Circle()
                    .fill(dotColor)
                    .frame(width: 8, height: 8)
                if !isLast {
                    Rectangle()
                        .fill(Color.white.opacity(0.12))
                        .frame(width: 1.5)
                        .frame(maxHeight: .infinity)
                }
            }
            .frame(width: 36)

            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    ObsidianPill(text: marketBadge(item.market ?? "crypto"), color: dotColor)
                    Text(item.author)
                        .font(IOSTheme.monoLabel)
                        .foregroundStyle(IOSTheme.textMuted)
                        .lineLimit(1)
                    Spacer()
                    if let firstTicker = item.tickers.first {
                        Button("\(firstTicker) →") {
                            let normalized = firstTicker.contains("/") || firstTicker.contains(".") ? firstTicker : (item.market == "us_stock" ? firstTicker : "\(firstTicker)/USDT")
                            env.openQuickFollow(
                                symbol: normalized,
                                side: item.sentimentLabel.lowercased() == "negative" ? "sell" : "buy",
                                thesis: "来自快讯催化：\(item.title)"
                            )
                        }
                        .font(.system(size: 10.5, weight: .bold, design: .monospaced))
                        .foregroundStyle(IOSTheme.accent)
                    }
                }

                Text(item.title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                    .fixedSize(horizontal: false, vertical: true)

                if let takeaway = item.aiTakeaway, !takeaway.isEmpty {
                    HStack(alignment: .top, spacing: 6) {
                        Rectangle()
                            .fill(IOSTheme.info)
                            .frame(width: 2)
                        Text("AI 解读：\(takeaway)")
                            .font(.system(size: 11))
                            .foregroundStyle(IOSTheme.info.opacity(0.95))
                    }
                    .padding(7)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(IOSTheme.info.opacity(0.10))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }
            .padding(10)
            .background(IOSTheme.surface)
            .clipShape(RoundedRectangle(cornerRadius: 12))
        }
    }

    // MARK: - Helpers & Actions

    private func marketBadge(_ raw: String) -> String {
        switch raw.lowercased() {
        case "a_share": return "A股"
        case "us_stock": return "美股"
        case "hk_stock": return "港股"
        case "macro": return "宏观"
        default: return "CRYPTO"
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
            feedbackMsg = "全市场扫描完成：新发现 \(res.createdCount ?? 0) 条量化机会"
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
            feedbackMsg = "已推送今日 A 股盘前挂单清单至已配置通知渠道"
            IOSHaptics.orderSuccess()
        } catch {
            errorMsg = "推送失败：\(error.localizedDescription)"
        }
        sendingDigest = false
    }
}

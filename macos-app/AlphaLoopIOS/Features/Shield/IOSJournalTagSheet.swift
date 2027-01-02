import SwiftUI

/// Clean Apple-native Trade Journal Review Sheet (Monochrome Selection Pills + Sticky Primary CTA).
struct IOSJournalTagSheet: View {
    private let trade: IOSJournalTradeItem
    @Bindable var env: IOSAppEnvironment

    @State private var setupTag: String
    @State private var selectedMistakes: Set<String>
    @State private var notesText: String
    @State private var isSaving = false
    @State private var errorMsg: String?

    private static let presetSetups = [
        L10n.zh("突破回踩", en: "Breakout Retest"),
        L10n.zh("均值回归", en: "Mean Reversion"),
        L10n.zh("顺势动量", en: "Trend Momentum"),
        L10n.zh("流动性扫损", en: "Liquidity Sweep"),
    ]

    private static let presetMistakes = [
        L10n.zh("追高", en: "Chasing"),
        L10n.zh("逆势", en: "Counter-trend"),
        L10n.zh("未设止损", en: "No stop"),
        L10n.zh("重仓", en: "Oversized"),
        L10n.zh("提前止盈", en: "Early exit"),
        L10n.zh("FOMO", en: "FOMO"),
    ]

    private var mistakeOptions: [String] {
        Self.presetMistakes + trade.mistakeTags.filter { !Self.presetMistakes.contains($0) }
    }

    init(trade: IOSJournalTradeItem, env: IOSAppEnvironment) {
        self.trade = trade
        self.env = env
        _setupTag = State(initialValue: trade.setupTag ?? "")
        _selectedMistakes = State(initialValue: Set(trade.mistakeTags))
        _notesText = State(initialValue: trade.notes)
    }

    var body: some View {
        NavigationStack {
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: IOSSpacing.md) {
                    summaryHeader
                    setupSection
                    mistakesSection
                    notesSection

                    if let errorMsg, !errorMsg.isEmpty {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.top, IOSSpacing.xs)
                .padding(.bottom, 96)
            }
            .safeAreaInset(edge: .bottom) {
                saveDock
            }
            .background(IOSTheme.background)
            .navigationTitle(L10n.IOS.reviewTag)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.cancel) { env.dismissSheet() }
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }
        }
    }

    private var summaryHeader: some View {
        let isShort = trade.side.lowercased() == "short" || trade.side.lowercased() == "sell"
        return HStack(spacing: 11) {
            IOSAssetGlyph(symbol: trade.symbol, size: 36)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 5) {
                    Text(trade.symbol).font(IOSTheme.cardTitle).foregroundStyle(IOSTheme.text)
                    Text(isShort ? L10n.IOS.short : L10n.IOS.long)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(isShort ? env.gainDownColor : env.gainUpColor)
                }
                Text("\(IOSTheme.formatPrice(trade.entryPrice)) → \(trade.exitPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                    .font(.system(size: 12))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.textSecondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd), font: IOSTheme.monoMetric)
                Text(IOSTheme.formatPct(trade.pnlPct))
                    .font(.system(size: 12))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.textSecondary)
            }
        }
        .padding(.bottom, 12)
        .overlay(alignment: .bottom) { IOSHairlineDivider() }
    }

    private var setupSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L10n.zh("交易形态 / Setup", en: "Setup Tag"))
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            TextField(L10n.zh("如：突破回踩 / 趋势延续", en: "e.g. Breakout Retest"), text: $setupTag)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .padding(.horizontal, IOSSpacing.sm)
                .frame(height: 44)
                .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(Self.presetSetups, id: \.self) { preset in
                        let active = setupTag == preset
                        Button {
                            IOSHaptics.selection()
                            setupTag = preset
                        } label: {
                            Text(preset)
                                .font(.system(size: 13, weight: .medium))
                                .padding(.horizontal, 12)
                                .frame(height: 32)
                                .background(active ? IOSTheme.primaryActionBg : IOSTheme.card, in: Capsule())
                                .foregroundStyle(active ? IOSTheme.primaryActionFg : IOSTheme.textSecondary)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    private var mistakesSection: some View {
        let cols = [GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6)]
        return VStack(alignment: .leading, spacing: 8) {
            Text(L10n.zh("复盘失误标签", en: "Mistake Tags"))
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            LazyVGrid(columns: cols, spacing: 6) {
                ForEach(mistakeOptions, id: \.self) { tag in
                    let selected = selectedMistakes.contains(tag)
                    Button {
                        IOSHaptics.selection()
                        if selected { selectedMistakes.remove(tag) } else { selectedMistakes.insert(tag) }
                    } label: {
                        Text(tag)
                            .font(.system(size: 13, weight: .medium))
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, minHeight: 34)
                            .background(selected ? IOSTheme.warning.opacity(0.18) : IOSTheme.card, in: Capsule())
                            .foregroundStyle(selected ? IOSTheme.warning : IOSTheme.textSecondary)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private var notesSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L10n.zh("复盘笔记", en: "Review Notes"))
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            TextEditor(text: $notesText)
                .scrollContentBackground(.hidden)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .frame(minHeight: 100)
                .padding(IOSSpacing.sm)
                .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        }
    }

    private var saveDock: some View {
        VStack(spacing: 0) {
            IOSHairlineDivider()
            Button {
                Task { await save() }
            } label: {
                HStack(spacing: 8) {
                    if isSaving { ProgressView().tint(IOSTheme.primaryActionFg) }
                    Text(isSaving ? L10n.IOS.loading : L10n.IOS.save)
                        .font(.system(size: 16, weight: .semibold))
                }
                .foregroundStyle(IOSTheme.primaryActionFg)
                .frame(maxWidth: .infinity)
                .frame(height: 50)
                .background(IOSTheme.primaryActionBg.opacity(isSaving ? 0.45 : 1.0), in: Capsule())
            }
            .buttonStyle(.iosCardPress)
            .disabled(isSaving)
            .accessibilityIdentifier("journal-tag-save-button")
            .padding(.horizontal, IOSSpacing.md)
            .padding(.vertical, 12)
        }
        .background(.ultraThinMaterial)
    }

    private func save() async {
        guard !isSaving else { return }
        isSaving = true
        errorMsg = nil
        defer { isSaving = false }

        do {
            let trimmedSetup = setupTag.trimmingCharacters(in: .whitespacesAndNewlines)
            _ = try await IOSJournalAPI(client: env.client).upsertTag(
                trade: trade,
                setupTag: trimmedSetup.isEmpty ? nil : trimmedSetup,
                mistakeTags: Array(selectedMistakes).sorted(),
                notes: notesText.trimmingCharacters(in: .whitespacesAndNewlines)
            )
            IOSHaptics.orderSuccess()
            env.journalRevision += 1
            env.dismissSheet()
            env.showToast(L10n.IOS.save)
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }
}

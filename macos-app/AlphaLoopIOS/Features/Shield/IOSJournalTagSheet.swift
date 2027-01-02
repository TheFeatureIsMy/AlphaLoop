import SwiftUI

/// Custom Frosted Trade Journal Review & Tagging Sheet (replaces raw SwiftUI Form).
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
                    // Trade Summary Card
                    HStack(spacing: IOSSpacing.sm) {
                        IOSAssetGlyph(symbol: trade.symbol, size: 38)
                        VStack(alignment: .leading, spacing: 3) {
                            HStack(spacing: 6) {
                                Text(trade.symbol)
                                    .font(IOSTheme.cardTitle)
                                    .foregroundStyle(IOSTheme.text)
                                IOSBadge(
                                    text: trade.side.uppercased(),
                                    color: trade.side.lowercased() == "short" || trade.side.lowercased() == "sell" ? env.gainDownColor : env.gainUpColor
                                )
                            }
                            Text("\(IOSTheme.formatPrice(trade.entryPrice)) → \(trade.exitPrice.map { IOSTheme.formatPrice($0) } ?? "—")")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd), font: IOSTheme.monoMetric)
                            PnLText(value: trade.pnlPct, color: env.gainColor(for: trade.pnlPct), format: .percent, font: IOSTheme.monoLabel)
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // Setup Tag Card
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        Text(L10n.zh("交易形态 / Setup", en: "Setup Tag"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                        TextField(L10n.zh("如：突破回踩 / 趋势延续", en: "e.g. Breakout Retest"), text: $setupTag)
                            .font(IOSTheme.bodyText)
                            .foregroundStyle(IOSTheme.text)
                            .padding(.horizontal, IOSSpacing.sm)
                            .frame(height: 42)
                            .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))

                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 6) {
                                ForEach(Self.presetSetups, id: \.self) { preset in
                                    let active = setupTag == preset
                                    Button {
                                        IOSHaptics.selection()
                                        setupTag = preset
                                    } label: {
                                        Text(preset)
                                            .font(IOSTheme.captionText)
                                            .padding(.horizontal, 11)
                                            .frame(height: 30)
                                            .background(active ? env.accountMode.accentColor.opacity(0.18) : IOSTheme.surface, in: Capsule())
                                            .foregroundStyle(active ? env.accountMode.accentColor : IOSTheme.textSecondary)
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // Mistake Tags Grid
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        Text(L10n.zh("复盘失误标签", en: "Mistake Tags"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)

                        LazyVGrid(
                            columns: [GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6)],
                            spacing: 6
                        ) {
                            ForEach(mistakeOptions, id: \.self) { tag in
                                let selected = selectedMistakes.contains(tag)
                                Button {
                                    IOSHaptics.selection()
                                    if selected { selectedMistakes.remove(tag) } else { selectedMistakes.insert(tag) }
                                } label: {
                                    Text(tag)
                                        .font(IOSTheme.captionText)
                                        .lineLimit(1)
                                        .frame(maxWidth: .infinity, minHeight: 34)
                                        .background(selected ? IOSTheme.warning.opacity(0.18) : IOSTheme.surface, in: Capsule())
                                        .foregroundStyle(selected ? IOSTheme.warning : IOSTheme.textSecondary)
                                        .overlay(Capsule().stroke(selected ? IOSTheme.warning.opacity(0.45) : IOSTheme.hairline, lineWidth: 0.75))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    // Notes Editor
                    VStack(alignment: .leading, spacing: IOSSpacing.xs) {
                        Text(L10n.zh("复盘笔记", en: "Review Notes"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                        TextEditor(text: $notesText)
                            .scrollContentBackground(.hidden)
                            .font(IOSTheme.bodyText)
                            .foregroundStyle(IOSTheme.text)
                            .frame(minHeight: 96)
                            .padding(IOSSpacing.xs)
                            .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    }
                    .iosCard(padding: IOSSpacing.sm)

                    if let errorMsg, !errorMsg.isEmpty {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }

                    Button {
                        Task { await save() }
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if isSaving { ProgressView().tint(IOSTheme.onAccent) }
                            Text(isSaving ? L10n.IOS.loading : L10n.IOS.save)
                                .font(IOSTheme.cardTitle)
                        }
                        .foregroundStyle(IOSTheme.onAccent)
                        .frame(maxWidth: .infinity)
                        .frame(height: 50)
                        .background(env.accountMode.accentColor.opacity(isSaving ? 0.5 : 1.0), in: Capsule())
                    }
                    .buttonStyle(.iosCardPress)
                    .disabled(isSaving)
                    .accessibilityIdentifier("journal-tag-save-button")
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.top, IOSSpacing.xs)
                .padding(.bottom, IOSSpacing.xl)
            }
            .background(Color.clear)
            .navigationTitle(L10n.IOS.reviewTag)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.cancel) { env.dismissSheet() }
                        .font(IOSTheme.bodyStrong)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button(L10n.IOS.save) {
                        Task { await save() }
                    }
                    .font(IOSTheme.bodyStrong)
                    .disabled(isSaving)
                }
            }
        }
    }

    private func save() async {
        guard !isSaving else { return }
        isSaving = true
        errorMsg = nil
        defer { isSaving = false }

        do {
            let trimmedSetup = setupTag.trimmingCharacters(in: .whitespacesAndNewlines)
            try await IOSJournalAPI(client: env.client).updateTradeTags(
                tradeId: trade.id,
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

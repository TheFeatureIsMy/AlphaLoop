import SwiftUI

struct IOSJournalTagSheet: View {
    private let trade: IOSJournalTradeItem
    @Bindable var env: IOSAppEnvironment

    @State private var setupTag: String
    @State private var selectedMistakes: Set<String>
    @State private var notesText: String
    @State private var isSaving = false
    @State private var errorMsg: String?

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
            Form {
                Section(L10n.zh("成交概览", en: "Trade Summary")) {
                    HStack {
                        Text(trade.symbol)
                            .font(IOSTheme.cardTitle)
                            .foregroundStyle(IOSTheme.text)
                        IOSBadge(
                            text: trade.side.uppercased(),
                            color: trade.side.lowercased() == "short" || trade.side.lowercased() == "sell" ? env.gainDownColor : env.gainUpColor
                        )
                        Spacer()
                        PnLText(value: trade.pnlUsd, color: env.gainColor(for: trade.pnlUsd))
                    }
                    HStack {
                        Text("\(L10n.IOS.entryPrice) \(IOSTheme.formatPrice(trade.entryPrice))")
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.textSecondary)
                        Spacer()
                        if let exit = trade.exitPrice {
                            Text("\(L10n.IOS.currentPrice) \(IOSTheme.formatPrice(exit))")
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    }
                    PnLText(
                        value: trade.pnlPct,
                        color: env.gainColor(for: trade.pnlPct),
                        format: .percent,
                        font: IOSTheme.mono
                    )
                }

                Section(L10n.IOS.setupTag) {
                    TextField(L10n.IOS.setupTag, text: $setupTag)
                        .font(IOSTheme.bodyText)
                }

                Section(L10n.IOS.mistakeTags) {
                    LazyVGrid(
                        columns: [GridItem(.flexible(), spacing: IOSSpacing.xs), GridItem(.flexible(), spacing: IOSSpacing.xs), GridItem(.flexible(), spacing: IOSSpacing.xs)],
                        spacing: IOSSpacing.xs
                    ) {
                        ForEach(mistakeOptions, id: \.self) { tag in
                            let selected = selectedMistakes.contains(tag)
                            Button {
                                if selected {
                                    selectedMistakes.remove(tag)
                                } else {
                                    selectedMistakes.insert(tag)
                                }
                            } label: {
                                Text(tag)
                                    .font(IOSTheme.captionText)
                                    .lineLimit(1)
                                    .minimumScaleFactor(0.8)
                                    .frame(maxWidth: .infinity, minHeight: 44)
                                    .background(
                                        selected ? IOSTheme.accent.opacity(0.2) : IOSTheme.surface,
                                        in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                    )
                                    .foregroundStyle(selected ? IOSTheme.accent : IOSTheme.textSecondary)
                                    .overlay(
                                        RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                                            .stroke(selected ? IOSTheme.accent.opacity(0.6) : IOSTheme.border, lineWidth: 1)
                                    )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                Section(L10n.IOS.notes) {
                    TextField(L10n.IOS.notes, text: $notesText, axis: .vertical)
                        .lineLimit(3...6)
                        .font(IOSTheme.bodyText)
                }

                if let errorMsg, !errorMsg.isEmpty {
                    Section {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }
                }

                Section {
                    Button {
                        Task { await save() }
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if isSaving { ProgressView().tint(IOSTheme.onAccent) }
                            Text(isSaving ? L10n.IOS.loading : L10n.IOS.save)
                                .font(IOSTheme.bodyStrong)
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.iosPrimary)
                    .disabled(isSaving)
                    .accessibilityIdentifier("journal-tag-save-button")
                }
                .listRowBackground(Color.clear)
            }
            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .tint(env.accountMode.accentColor)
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

        let cleanSetup = setupTag.trimmingCharacters(in: .whitespacesAndNewlines)
        let orderedMistakes = mistakeOptions.filter { selectedMistakes.contains($0) }

        do {
            _ = try await IOSJournalAPI(client: env.client).upsertTag(
                trade: trade,
                setupTag: cleanSetup.isEmpty ? nil : cleanSetup,
                mistakeTags: orderedMistakes,
                notes: notesText
            )
            IOSHaptics.orderSuccess()
            env.journalRevision += 1
            env.showToast(L10n.zh("复盘标签已保存", en: "Review tags saved"))
            env.dismissSheet()
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }
}

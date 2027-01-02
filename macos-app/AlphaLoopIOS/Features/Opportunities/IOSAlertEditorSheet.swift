import SwiftUI

/// Custom Frosted Bento Alert Rule Editor (replaces raw SwiftUI Form).
struct IOSAlertEditorSheet: View {
    @Bindable var env: IOSAppEnvironment
    private let referencePrice: Double?

    @State private var symbolText: String
    @State private var condition: IOSAlertCondition = .priceAbove
    @State private var thresholdText: String
    @State private var cooldownMinutes: Int = 30
    @State private var noteText = ""
    @State private var isSaving = false
    @State private var errorMsg: String?

    init(env: IOSAppEnvironment, symbol: String?, referencePrice: Double?) {
        self.env = env
        self.referencePrice = referencePrice
        let initialSymbol = (symbol?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false) ? symbol! : "BTC/USDT"
        _symbolText = State(initialValue: initialSymbol)
        _thresholdText = State(initialValue: Self.inputString(IOSAlertCondition.priceAbove.defaultThreshold(referencePrice: referencePrice)))
    }

    private var parsedThreshold: Double? {
        Double(thresholdText.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: ",", with: "."))
    }

    private var canSave: Bool {
        !symbolText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && (parsedThreshold?.isFinite ?? false)
            && !isSaving
    }

    var body: some View {
        NavigationStack {
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: IOSSpacing.md) {
                    symbolCard
                    conditionCard
                    thresholdAndCooldownCard

                    if let errorMsg, !errorMsg.isEmpty {
                        IOSStatusBanner(message: errorMsg, kind: .error, onDismiss: { self.errorMsg = nil })
                    }

                    saveButton
                }
                .padding(.horizontal, IOSSpacing.md)
                .padding(.top, IOSSpacing.xs)
                .padding(.bottom, IOSSpacing.xl)
            }
            .background(Color.clear)
            .navigationTitle(L10n.IOS.newAlert)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.cancel) { env.dismissSheet() }
                        .font(IOSTheme.bodyStrong)
                }
            }
        }
    }

    private var symbolCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            Text(L10n.zh("监控标的", en: "Symbol"))
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)
            HStack(spacing: IOSSpacing.sm) {
                IOSAssetGlyph(symbol: symbolText, size: 36)
                TextField("BTC/USDT", text: $symbolText)
                    .textInputAutocapitalization(.characters)
                    .autocorrectionDisabled()
                    .font(IOSTheme.monoMetric)
                    .foregroundStyle(IOSTheme.text)
                    .accessibilityIdentifier("alert-symbol-field")
            }
            .padding(IOSSpacing.sm)
            .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    private var conditionCard: some View {
        let columns = [
            GridItem(.flexible(), spacing: 6),
            GridItem(.flexible(), spacing: 6),
        ]
        return VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            Text(L10n.IOS.alertCondition)
                .font(IOSTheme.captionText)
                .foregroundStyle(IOSTheme.textSecondary)

            LazyVGrid(columns: columns, spacing: 6) {
                ForEach(IOSAlertCondition.allCases) { item in
                    conditionButton(item)
                }
            }
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    private func conditionButton(_ item: IOSAlertCondition) -> some View {
        let active = condition == item
        let accent = env.accountMode.accentColor
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        return Button {
            IOSHaptics.selection()
            condition = item
            thresholdText = Self.inputString(item.defaultThreshold(referencePrice: referencePrice))
        } label: {
            Text(item.label)
                .font(IOSTheme.captionText)
                .fontWeight(active ? .semibold : .regular)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity, minHeight: 36)
                .padding(.horizontal, 8)
                .background(active ? accent.opacity(0.18) : IOSTheme.surface, in: shape)
                .foregroundStyle(active ? accent : IOSTheme.textSecondary)
                .overlay(
                    shape.stroke(active ? accent.opacity(0.45) : IOSTheme.hairline, lineWidth: 0.75)
                )
        }
        .buttonStyle(.plain)
    }

    private var thresholdAndCooldownCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            VStack(alignment: .leading, spacing: 4) {
                Text(condition.unit.isEmpty ? L10n.IOS.alertThreshold : "\(L10n.IOS.alertThreshold) (\(condition.unit))")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                TextField("0", text: $thresholdText)
                    .keyboardType(.decimalPad)
                    .font(.system(size: 22, weight: .bold, design: .monospaced))
                    .foregroundStyle(IOSTheme.text)
                    .padding(.horizontal, IOSSpacing.sm)
                    .frame(height: 48)
                    .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
            }

            VStack(alignment: .leading, spacing: 6) {
                Text(L10n.IOS.cooldownMinutes)
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                HStack(spacing: 6) {
                    ForEach([5, 15, 30, 60, 240], id: \.self) { mins in
                        cooldownButton(mins)
                    }
                }
            }

            TextField(L10n.zh("备注说明（可选）", en: "Note (optional)"), text: $noteText)
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .padding(.horizontal, IOSSpacing.sm)
                .frame(height: 42)
                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
        }
        .iosCard(padding: IOSSpacing.sm)
    }

    private func cooldownButton(_ mins: Int) -> some View {
        let active = cooldownMinutes == mins
        let accent = env.accountMode.accentColor
        return Button {
            IOSHaptics.selection()
            cooldownMinutes = mins
        } label: {
            Text(mins >= 60 ? "\(mins / 60)h" : "\(mins)m")
                .font(IOSTheme.monoLabel)
                .frame(maxWidth: .infinity, minHeight: 34)
                .background(active ? accent.opacity(0.18) : IOSTheme.surface, in: Capsule())
                .foregroundStyle(active ? accent : IOSTheme.textSecondary)
        }
        .buttonStyle(.plain)
    }

    private var saveButton: some View {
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
            .background(env.accountMode.accentColor.opacity(canSave ? 1.0 : 0.38), in: Capsule())
        }
        .buttonStyle(.iosCardPress)
        .disabled(!canSave)
        .accessibilityIdentifier("alert-save-button")
    }

    private func save() async {
        guard canSave, let threshold = parsedThreshold else { return }
        isSaving = true
        errorMsg = nil
        defer { isSaving = false }

        do {
            _ = try await IOSAlertAPI(client: env.client).createAlert(
                symbol: symbolText,
                conditionType: condition.rawValue,
                threshold: threshold,
                note: noteText.trimmingCharacters(in: .whitespacesAndNewlines),
                channels: ["inbox"],
                cooldownMinutes: cooldownMinutes
            )
            IOSHaptics.orderSuccess()
            env.alertsRevision += 1
            env.dismissSheet()
            env.showToast(L10n.IOS.save)
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }

    private static func inputString(_ value: Double) -> String {
        if value >= 1000 { return String(format: "%.2f", value) }
        if value >= 1 { return String(format: "%.2f", value) }
        return String(format: "%.4f", value)
    }
}

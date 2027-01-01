import SwiftUI

struct IOSAlertEditorSheet: View {
    @Bindable var env: IOSAppEnvironment
    private let referencePrice: Double?

    @State private var symbolText: String
    @State private var condition: IOSAlertCondition = .priceAbove
    @State private var thresholdText: String
    @State private var cooldownText = "30"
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
            Form {
                Section(L10n.IOS.alertCondition) {
                    TextField(L10n.zh("交易对", en: "Symbol"), text: $symbolText)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .font(IOSTheme.monoMetric)
                        .accessibilityIdentifier("alert-symbol-field")

                    Picker(L10n.IOS.alertCondition, selection: $condition) {
                        ForEach(IOSAlertCondition.allCases) { item in
                            Text(item.label).tag(item)
                        }
                    }
                    .onChange(of: condition) { _, newValue in
                        thresholdText = Self.inputString(newValue.defaultThreshold(referencePrice: referencePrice))
                    }

                    HStack {
                        TextField(L10n.IOS.threshold, text: $thresholdText)
                            .keyboardType(.numbersAndPunctuation)
                            .font(IOSTheme.monoMetric)
                            .accessibilityIdentifier("alert-threshold-field")
                        if !condition.unit.isEmpty {
                            Text(condition.unit)
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    }

                    if let hint = condition.hint {
                        Text(hint)
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }

                    TextField(L10n.IOS.cooldownMinutes, text: $cooldownText)
                        .keyboardType(.numberPad)
                        .font(IOSTheme.mono)
                }
                .font(IOSTheme.bodyText)

                Section(L10n.IOS.note) {
                    TextField(L10n.IOS.note, text: $noteText, axis: .vertical)
                        .lineLimit(2...4)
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
                    .disabled(!canSave)
                    .accessibilityIdentifier("alert-save-button")
                }
                .listRowBackground(Color.clear)
            }
            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .tint(env.accountMode.accentColor)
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

    private func save() async {
        guard !isSaving else { return }
        guard let threshold = parsedThreshold, threshold.isFinite else {
            errorMsg = L10n.zh("请输入有效的数值阈值", en: "Enter a valid numeric threshold")
            return
        }
        let cooldown = min(1440, max(1, Int(cooldownText) ?? 30))
        isSaving = true
        errorMsg = nil
        defer { isSaving = false }

        do {
            _ = try await IOSAlertAPI(client: env.client).createAlert(
                symbol: symbolText,
                conditionType: condition.rawValue,
                threshold: threshold,
                note: noteText.trimmingCharacters(in: .whitespacesAndNewlines),
                cooldownMinutes: cooldown
            )
            IOSHaptics.orderSuccess()
            env.alertsRevision += 1
            env.showToast(L10n.IOS.alertSaved)
            env.dismissSheet()
        } catch {
            IOSHaptics.warning()
            errorMsg = IOSActionErrorText.format(error)
        }
    }

    private static func inputString(_ value: Double) -> String {
        if value.truncatingRemainder(dividingBy: 1) == 0 {
            return String(Int(value))
        }
        return String(format: "%.4f", value)
            .replacingOccurrences(of: "0+$", with: "", options: .regularExpression)
            .replacingOccurrences(of: "\\.$", with: "", options: .regularExpression)
    }
}

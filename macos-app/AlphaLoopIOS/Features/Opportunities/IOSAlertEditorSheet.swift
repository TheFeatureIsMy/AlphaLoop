import SwiftUI

/// Clean Apple-native Alert Rule Editor Sheet (Zero Neon Outlines, Pure Monochrome CTA).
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
                    ticketFields
                    conditionSection
                    cooldownSection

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
            .navigationTitle(L10n.IOS.newAlert)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(L10n.IOS.cancel) { env.dismissSheet() }
                        .foregroundStyle(IOSTheme.textSecondary)
                }
            }
        }
    }

    private var ticketFields: some View {
        VStack(spacing: 0) {
            HStack {
                Text(L10n.zh("监控标的", en: "Symbol"))
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                TextField("BTC/USDT", text: $symbolText)
                    .textInputAutocapitalization(.characters)
                    .autocorrectionDisabled()
                    .multilineTextAlignment(.trailing)
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(IOSTheme.text)
                    .accessibilityIdentifier("alert-symbol-field")
            }
            .padding(.vertical, 13)
            IOSHairlineDivider()

            HStack {
                Text(condition.unit.isEmpty ? L10n.IOS.threshold : "\(L10n.IOS.threshold) (\(condition.unit))")
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                TextField("0", text: $thresholdText)
                    .keyboardType(.decimalPad)
                    .multilineTextAlignment(.trailing)
                    .font(.system(size: 18, weight: .bold))
                    .monospacedDigit()
                    .foregroundStyle(IOSTheme.text)
            }
            .padding(.vertical, 13)
            IOSHairlineDivider()

            HStack {
                Text(L10n.zh("备注", en: "Note"))
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                Spacer()
                TextField(L10n.zh("可选说明", en: "Optional"), text: $noteText)
                    .multilineTextAlignment(.trailing)
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.text)
            }
            .padding(.vertical, 13)
            IOSHairlineDivider()
        }
    }

    private var conditionSection: some View {
        let columns = [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)]
        return VStack(alignment: .leading, spacing: 8) {
            Text(L10n.IOS.alertCondition)
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            LazyVGrid(columns: columns, spacing: 8) {
                ForEach(IOSAlertCondition.allCases) { item in
                    conditionButton(item)
                }
            }
        }
    }

    private func conditionButton(_ item: IOSAlertCondition) -> some View {
        let active = condition == item
        return Button {
            IOSHaptics.selection()
            condition = item
            thresholdText = Self.inputString(item.defaultThreshold(referencePrice: referencePrice))
        } label: {
            Text(item.label)
                .font(.system(size: 13, weight: .semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity, minHeight: 36)
                .padding(.horizontal, 8)
                .background(active ? IOSTheme.primaryActionBg : IOSTheme.card, in: Capsule())
                .foregroundStyle(active ? IOSTheme.primaryActionFg : IOSTheme.textSecondary)
        }
        .buttonStyle(.plain)
    }

    private var cooldownSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L10n.IOS.cooldownMinutes)
                .font(.system(size: 13))
                .foregroundStyle(IOSTheme.textSecondary)
            HStack(spacing: 6) {
                ForEach([5, 15, 30, 60, 240], id: \.self) { mins in
                    cooldownButton(mins)
                }
            }
        }
    }

    private func cooldownButton(_ mins: Int) -> some View {
        let active = cooldownMinutes == mins
        return Button {
            IOSHaptics.selection()
            cooldownMinutes = mins
        } label: {
            Text(mins >= 60 ? "\(mins / 60)h" : "\(mins)m")
                .font(.system(size: 13, weight: .semibold))
                .monospacedDigit()
                .frame(maxWidth: .infinity, minHeight: 34)
                .background(active ? IOSTheme.primaryActionBg : IOSTheme.card, in: Capsule())
                .foregroundStyle(active ? IOSTheme.primaryActionFg : IOSTheme.textSecondary)
        }
        .buttonStyle(.plain)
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
                .background(IOSTheme.primaryActionBg.opacity(canSave ? 1.0 : 0.35), in: Capsule())
            }
            .buttonStyle(.iosCardPress)
            .disabled(!canSave)
            .accessibilityIdentifier("alert-save-button")
            .padding(.horizontal, IOSSpacing.md)
            .padding(.vertical, 12)
        }
        .background(.ultraThinMaterial)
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

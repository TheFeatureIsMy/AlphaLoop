import SwiftUI

struct IOSDailyCardRiskPulse: Decodable, Sendable {
    let firewallBlocked: Bool
    let activeDeployments: Int
    let nautilusActiveDeployments: Int
    let overfittingGatesPassed: Int
    let overfittingGatesBlocked: Int

    enum CodingKeys: String, CodingKey {
        case firewallBlocked = "firewall_blocked"
        case activeDeployments = "active_deployments"
        case nautilusActiveDeployments = "nautilus_active_deployments"
        case overfittingGatesPassed = "overfitting_gates_passed"
        case overfittingGatesBlocked = "overfitting_gates_blocked"
    }
}

struct IOSDailyCardWatchlistItem: Decodable, Identifiable, Sendable {
    var id: String { symbol }
    let symbol: String
    let available: Bool
    let price: Double?
    let changePct24h: Double?
    let rsi14: Double?
    let actionTag: String
    let summary: String

    enum CodingKeys: String, CodingKey {
        case symbol, available, price, summary
        case changePct24h = "change_pct_24h"
        case rsi14 = "rsi_14"
        case actionTag = "action_tag"
    }
}

struct IOSDailyCardPolymarketRadar: Decodable, Sendable {
    let actionableCount: Int
    let totalProposedNotionalUsd: Double

    enum CodingKeys: String, CodingKey {
        case actionableCount = "actionable_count"
        case totalProposedNotionalUsd = "total_proposed_notional_usd"
    }
}

struct IOSDailyCardPortfolioDigest: Decodable, Sendable {
    let trades24h: Int
    let realizedPnl24hUsd: Double

    enum CodingKeys: String, CodingKey {
        case trades24h = "trades_24h"
        case realizedPnl24hUsd = "realized_pnl_24h_usd"
    }
}

struct IOSDailyDecisionCardResponse: Decodable, Sendable {
    let dateUtc8: String
    let headline: String
    let riskPulse: IOSDailyCardRiskPulse
    let watchlist: [IOSDailyCardWatchlistItem]
    let polymarketRadar: IOSDailyCardPolymarketRadar
    let portfolioDigest: IOSDailyCardPortfolioDigest

    enum CodingKeys: String, CodingKey {
        case headline, watchlist
        case dateUtc8 = "date_utc8"
        case riskPulse = "risk_pulse"
        case polymarketRadar = "polymarket_radar"
        case portfolioDigest = "portfolio_digest"
    }
}

/// High-SNR Daily Decision Card embedded in the iOS Pulse tab (zero-honesty: unavailable quotes render "—").
struct IOSDailyDecisionCardView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var card: IOSDailyDecisionCardResponse?
    @State private var isLoading = false

    var body: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                Text(L10n.zh("每日决策看板", en: "Daily Decision Card"))
                    .font(.system(size: 16, weight: .bold))
                    .foregroundStyle(IOSTheme.text)
                if let date = card?.dateUtc8 {
                    Text(date)
                        .font(.system(size: 11, weight: .medium, design: .monospaced))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                Spacer()
                Button {
                    Task { await loadCard() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(IOSTheme.textSecondary)
                }
                .disabled(isLoading)
            }

            if let card {
                Text(card.headline)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(card.riskPulse.firewallBlocked ? IOSTheme.riskDanger : IOSTheme.text)

                HStack(spacing: IOSSpacing.sm) {
                    Text(
                        L10n.zh(
                            "门禁 \(card.riskPulse.overfittingGatesPassed) 通过 / \(card.riskPulse.overfittingGatesBlocked) 阻断",
                            en: "Gates \(card.riskPulse.overfittingGatesPassed) pass / \(card.riskPulse.overfittingGatesBlocked) block"
                        )
                    )
                    Spacer()
                    Text("Nautilus \(card.riskPulse.nautilusActiveDeployments)")
                }
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundStyle(IOSTheme.textSecondary)

                Divider()

                ForEach(card.watchlist.prefix(5)) { item in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.symbol)
                                .font(.system(size: 13, weight: .bold, design: .monospaced))
                                .foregroundStyle(IOSTheme.text)
                            Text(item.summary)
                                .font(.system(size: 11))
                                .foregroundStyle(IOSTheme.textSecondary)
                                .lineLimit(1)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            if item.available, let px = item.price {
                                Text(IOSTheme.formatUSD(px))
                                    .font(.system(size: 13, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.text)
                            } else {
                                Text("—")
                                    .font(.system(size: 13, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                            if let chg = item.changePct24h {
                                Text(String(format: "%+.2f%%", chg))
                                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                                    .foregroundStyle(env.gainColor(for: chg))
                            } else {
                                Text("—")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                        }
                    }
                    .padding(.vertical, 2)
                }

                if card.polymarketRadar.actionableCount > 0 {
                    Divider()
                    HStack {
                        Text(
                            L10n.zh(
                                "Polymarket 偏差机会：\(card.polymarketRadar.actionableCount) 个",
                                en: "Polymarket edges: \(card.polymarketRadar.actionableCount)"
                            )
                        )
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(IOSTheme.text)
                        Spacer()
                        Text(IOSTheme.formatUSD(card.polymarketRadar.totalProposedNotionalUsd))
                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                            .foregroundStyle(IOSTheme.text)
                    }
                }
            } else if isLoading {
                ProgressView()
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.vertical, IOSSpacing.sm)
            }
        }
        .padding(IOSSpacing.md)
        .background(IOSTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .padding(.top, IOSSpacing.md)
        .task(id: env.apiBaseURL.absoluteString) {
            await loadCard()
        }
    }

    private func loadCard() async {
        guard !env.isUITestMockMode else { return }
        isLoading = true
        defer { isLoading = false }
        if let fetched: IOSDailyDecisionCardResponse = try? await env.client.get("/api/v2/daily-card") {
            card = fetched
        }
    }
}

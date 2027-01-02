import Foundation

// MARK: - Single Root Sheet (Exactly One `.sheet(item:)` on IOSRootView)

enum IOSSheet: Identifiable, Hashable {
    case profile
    case follow(IOSFollowDraft)
    case alertEditor(symbol: String?, referencePrice: Double?)
    case journalTag(IOSJournalTradeItem)

    var id: String {
        switch self {
        case .profile:
            return "sheet.profile"
        case .follow(let draft):
            return "sheet.\(draft.id)"
        case .alertEditor(let symbol, let referencePrice):
            let px = referencePrice.map { String(format: "%.8f", $0) } ?? ""
            return "sheet.alertEditor|\(symbol ?? "")|\(px)"
        case .journalTag(let trade):
            return "sheet.journalTag|\(trade.tradeRef)"
        }
    }
}

// MARK: - Deep Link Destination & Pure Parser

enum IOSDeepLinkDestination: Equatable {
    case tab(IOSTab)
    case signal(String)
    case symbol(String)
    case opportunities(IOSOpportunitiesSegment)
    case alertEditor(symbol: String?, referencePrice: Double?)
    case follow(symbol: String, side: String)
}

enum IOSDeepLinkParser {
    nonisolated static func parse(_ url: URL) -> IOSDeepLinkDestination? {
        guard url.scheme?.lowercased() == "alphaloop" else { return nil }
        guard let comps = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }

        var queryMap: [String: String] = [:]
        for item in comps.queryItems ?? [] {
            if let value = item.value { queryMap[item.name.lowercased()] = value }
        }

        let pathSegments = comps.percentEncodedPath
            .split(separator: "/")
            .map { seg -> String in
                let s = String(seg)
                return s.removingPercentEncoding ?? s
            }

        let host: String
        let subSegments: [String]
        if let rawHost = url.host?.lowercased(), !rawHost.isEmpty {
            host = rawHost
            subSegments = pathSegments
        } else if let first = pathSegments.first {
            host = first.lowercased()
            subSegments = Array(pathSegments.dropFirst())
        } else {
            return nil
        }

        func cleanQuery(_ key: String) -> String? {
            guard let v = queryMap[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty else { return nil }
            return v
        }

        switch host {
        case "signal":
            guard let id = cleanQuery("id") ?? subSegments.first.flatMap({ $0.isEmpty ? nil : $0 }) else { return nil }
            return .signal(id)

        case "symbol":
            var raw: String
            if let q = cleanQuery("symbol") {
                raw = q
            } else {
                raw = subSegments.joined(separator: "/")
            }
            if !raw.contains("/") && raw.contains("-") {
                raw = raw.replacingOccurrences(of: "-", with: "/")
            }
            guard !raw.isEmpty else { return nil }
            return .symbol(raw)

        case "alerts":
            if subSegments.first?.lowercased() == "new" {
                let ref = cleanQuery("ref").flatMap(Double.init) ?? cleanQuery("reference_price").flatMap(Double.init)
                return .alertEditor(symbol: cleanQuery("symbol"), referencePrice: ref)
            }
            return .opportunities(.alerts)

        case "radar", "scanner":
            return .opportunities(.radar)

        case "news", "wire", "digest":
            return .opportunities(.news)

        case "opportunities", "signals", "research", "markets":
            return .opportunities(.signals)

        case "order", "follow":
            let sym = cleanQuery("symbol") ?? "BTC/USDT"
            let side = cleanQuery("side") ?? "buy"
            return .follow(symbol: sym, side: side)

        case "pulse", "home", "dashboard":
            return .tab(.pulse)

        case "strategies", "arena", "trade", "execution":
            return .tab(.strategies)

        case "shield", "risk", "emergency":
            return .tab(.shield)

        default:
            return nil
        }
    }
}

// MARK: - Pure Navigation Reducer (3-Tab Cockpit IA + Push Drill-Down for Opportunities)

struct IOSNavigationSnapshot: Equatable {
    var selectedTab: IOSTab
    var opportunitySegment: IOSOpportunitiesSegment
    var navigationPaths: [IOSTab: [IOSRoute]]
    var activeSheet: IOSSheet?

    static func initialPaths() -> [IOSTab: [IOSRoute]] {
        var paths: [IOSTab: [IOSRoute]] = [:]
        for tab in IOSTab.allCases { paths[tab] = [] }
        return paths
    }

    static var initial: IOSNavigationSnapshot {
        IOSNavigationSnapshot(
            selectedTab: .pulse,
            opportunitySegment: .signals,
            navigationPaths: initialPaths(),
            activeSheet: nil
        )
    }

    mutating func resetAllStacksToRoot() {
        for tab in IOSTab.allCases {
            navigationPaths[tab] = []
        }
    }

    mutating func apply(_ destination: IOSDeepLinkDestination) {
        switch destination {
        case .tab(let tab):
            selectedTab = tab

        case .signal(let id):
            selectedTab = .pulse
            opportunitySegment = .signals
            navigationPaths[.pulse] = [.signalDetail(id)]
            activeSheet = nil

        case .symbol(let symbol):
            let route = IOSRoute.symbol(IOSSymbolInspection(symbol: symbol))
            var path = navigationPaths[selectedTab] ?? []
            if path.last != route {
                path.append(route)
            }
            navigationPaths[selectedTab] = path

        case .opportunities(let segment):
            selectedTab = .pulse
            opportunitySegment = segment
            navigationPaths[.pulse] = [.opportunities(segment)]

        case .alertEditor(let symbol, let referencePrice):
            selectedTab = .pulse
            opportunitySegment = .alerts
            navigationPaths[.pulse] = [.opportunities(.alerts)]
            activeSheet = .alertEditor(symbol: symbol, referencePrice: referencePrice)

        case .follow(let symbol, let side):
            selectedTab = .pulse
            activeSheet = .follow(IOSFollowDraft.quick(symbol: symbol, side: side))
        }
    }
}

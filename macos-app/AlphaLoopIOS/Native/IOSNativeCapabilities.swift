@preconcurrency import BackgroundTasks
import SwiftUI
import UIKit
@preconcurrency import UserNotifications

// MARK: - 1. Native Tactile Haptics Engine

@MainActor
enum IOSHaptics {
    private static let selectionGen = UISelectionFeedbackGenerator()
    private static let lightGen = UIImpactFeedbackGenerator(style: .light)
    private static let mediumGen = UIImpactFeedbackGenerator(style: .medium)
    private static let heavyGen = UIImpactFeedbackGenerator(style: .heavy)
    private static let notifyGen = UINotificationFeedbackGenerator()

    static func selection() {
        selectionGen.selectionChanged()
    }

    static func lightTap() {
        lightGen.impactOccurred()
    }

    static func mediumTap() {
        mediumGen.impactOccurred()
    }

    static func orderSuccess() {
        notifyGen.notificationOccurred(.success)
    }

    static func warning() {
        notifyGen.notificationOccurred(.warning)
    }

    static func emergencyImpact() {
        heavyGen.impactOccurred(intensity: 1.0)
        notifyGen.notificationOccurred(.error)
    }
}

// MARK: - 2. Native Local Notifications (UNUserNotificationCenter — Zero APNs Cert Required)

@MainActor
@Observable
final class IOSNotificationManager: NSObject, UNUserNotificationCenterDelegate {
    var authorizationStatus: UNAuthorizationStatus = .notDetermined
    var onDeepLink: ((URL) -> Void)?

    override init() {
        super.init()
        UNUserNotificationCenter.current().delegate = self
    }

    func refreshStatus() async {
        authorizationStatus = await Self.fetchAuthorizationStatus()
    }

    nonisolated private static func fetchAuthorizationStatus() async -> UNAuthorizationStatus {
        await withCheckedContinuation { continuation in
            UNUserNotificationCenter.current().getNotificationSettings { settings in
                continuation.resume(returning: settings.authorizationStatus)
            }
        }
    }

    func requestAuthorization() async -> Bool {
        do {
            let granted = try await UNUserNotificationCenter.current()
                .requestAuthorization(options: [.alert, .badge, .sound])
            await refreshStatus()
            return granted
        } catch {
            return false
        }
    }

    func postLocalNotification(
        id: String = UUID().uuidString,
        title: String,
        body: String,
        deepLink: String = "alphaloop://signals",
        isCritical: Bool = false
    ) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        content.interruptionLevel = isCritical ? .timeSensitive : .active
        content.userInfo = ["deepLink": deepLink]

        let request = UNNotificationRequest(identifier: id, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }

    func updateBadgeCount(_ count: Int) {
        Task {
            try? await UNUserNotificationCenter.current().setBadgeCount(max(0, count))
        }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .badge]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse
    ) async {
        if let raw = response.notification.request.content.userInfo["deepLink"] as? String,
           let url = URL(string: raw) {
            await MainActor.run {
                self.onDeepLink?(url)
            }
        }
    }
}

// MARK: - 3. Real-Time Authenticated WebSocket Client (Ticket Auth + Auto-Reconnect)

private struct IOSWSTicketResponse: Decodable {
    let ticket: String
}

@MainActor
@Observable
final class IOSRealtimeSocket {
    enum State: String {
        case disconnected = "离线"
        case connecting = "连接中"
        case connected = "WSS 实时"
    }

    var state: State = .disconnected
    var lastEventSummary: String?
    var lastMessageAt: Date?
    var eventCounter: Int = 0
    var signalRevision: Int = 0
    var riskRevision: Int = 0

    var onChannelEvent: ((String, [String: Any]) -> Void)?

    private var task: URLSessionWebSocketTask?
    private var listenTask: Task<Void, Never>?
    private var pingTask: Task<Void, Never>?
    private var reconnectAttempts = 0
    private var activeClient: (any NetworkClientProtocol)?

    func connect(client: any NetworkClientProtocol) {
        disconnect()
        activeClient = client
        state = .connecting
        listenTask = Task { [weak self] in
            await self?.runConnectionLoop(client: client)
        }
    }

    func disconnect() {
        listenTask?.cancel()
        listenTask = nil
        pingTask?.cancel()
        pingTask = nil
        task?.cancel(with: .normalClosure, reason: nil)
        task = nil
        state = .disconnected
    }

    private func runConnectionLoop(client: any NetworkClientProtocol) async {
        while !Task.isCancelled {
            do {
                state = .connecting
                let ticketResp: IOSWSTicketResponse = try await client.post("/auth/ws-ticket", body: [String: String]())
                guard var comps = URLComponents(url: client.baseURL, resolvingAgainstBaseURL: false) else {
                    throw URLError(.badURL)
                }
                comps.scheme = (comps.scheme == "https") ? "wss" : "ws"
                comps.path = "/ws"
                comps.queryItems = [URLQueryItem(name: "ticket", value: ticketResp.ticket)]
                guard let wsURL = comps.url else { throw URLError(.badURL) }

                let ws = URLSession.shared.webSocketTask(with: wsURL)
                self.task = ws
                ws.resume()

                // Subscribe to live quant channels (aligned with backend ws_manager channels)
                let subPayload: [String: Any] = [
                    "action": "subscribe",
                    "channels": ["signal_new", "notifications", "risk_alert", "price_alert", "risk"],
                ]
                if let data = try? JSONSerialization.data(withJSONObject: subPayload),
                   let str = String(data: data, encoding: .utf8) {
                    try await ws.send(.string(str))
                }

                state = .connected
                reconnectAttempts = 0
                startPingLoop(ws: ws)

                while !Task.isCancelled {
                    let message = try await ws.receive()
                    switch message {
                    case .string(let text):
                        handleRawJSON(text)
                    case .data(let data):
                        if let text = String(data: data, encoding: .utf8) {
                            handleRawJSON(text)
                        }
                    @unknown default:
                        break
                    }
                }
            } catch {
                pingTask?.cancel()
                task?.cancel(with: .goingAway, reason: nil)
                task = nil
                state = .disconnected
                reconnectAttempts = min(reconnectAttempts + 1, 6)
                let delay = min(30, Int(pow(2.0, Double(reconnectAttempts))))
                try? await Task.sleep(for: .seconds(delay))
            }
        }
    }

    private func startPingLoop(ws: URLSessionWebSocketTask) {
        pingTask?.cancel()
        pingTask = Task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(25))
                guard !Task.isCancelled else { break }
                try? await ws.send(.string("{\"action\":\"ping\"}"))
            }
        }
    }

    func handleRawJSON(_ text: String) {
        guard let data = text.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let channel = obj["channel"] as? String else { return }
        let payload = obj["data"] as? [String: Any] ?? [:]
        lastMessageAt = Date()
        eventCounter += 1
        lastEventSummary = channel
        if channel == "signal_new" || channel == "notifications" {
            signalRevision += 1
        }
        if channel == "risk_alert" || channel == "risk" || channel == "price_alert" {
            riskRevision += 1
        }
        onChannelEvent?(channel, payload)
    }
}

// MARK: - 4. Native Background App Refresh (BGAppRefreshTask)

enum IOSBackgroundRefresh {
    static let taskIdentifier = "com.alphaloop.ios.refresh"

    static func register() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskIdentifier, using: nil) { task in
            guard let refreshTask = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            handle(refreshTask)
        }
    }

    static func scheduleNext() {
        let request = BGAppRefreshTaskRequest(identifier: taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }

    private final class SendableBGTask: @unchecked Sendable {
        let raw: BGAppRefreshTask
        init(_ raw: BGAppRefreshTask) { self.raw = raw }
    }

    private static func handle(_ task: BGAppRefreshTask) {
        scheduleNext()
        let box = SendableBGTask(task)
        let work = Task {
            let client = LiveNetworkClient(baseURL: IOSConfig.apiBaseURL)
            guard KeychainService.accessToken != nil else {
                box.raw.setTaskCompleted(success: true)
                return
            }
            do {
                let risk = try await APIRiskBFF(client: client).getOverview()
                let abnormal = risk.emergencyLocked || risk.state.lowercased() != "normal"
                if abnormal {
                    let content = UNMutableNotificationContent()
                    content.title = "AlphaLoop 风控预警"
                    content.body = risk.emergencyLocked
                        ? "账户已进入急停锁定状态，点击立即查看风控台。"
                        : "当前风险状态：\(risk.state.uppercased())，请及时核查持仓。"
                    content.sound = .default
                    content.interruptionLevel = .timeSensitive
                    content.userInfo = ["deepLink": "alphaloop://shield"]
                    let req = UNNotificationRequest(identifier: "bg-risk-alert", content: content, trigger: nil)
                    try? await UNUserNotificationCenter.current().add(req)
                }
                box.raw.setTaskCompleted(success: true)
            } catch {
                box.raw.setTaskCompleted(success: false)
            }
        }
        box.raw.expirationHandler = {
            work.cancel()
        }
    }
}

// MARK: - 5. Home Screen Haptic Touch Quick Actions (AppDelegate)

final class IOSQuickActionsDelegate: NSObject, UIApplicationDelegate {
    nonisolated(unsafe) static var pendingDeepLink: URL?
    nonisolated(unsafe) static var onShortcutURL: ((URL) -> Void)?

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        IOSBackgroundRefresh.register()
        registerShortcuts(for: application)
        if let shortcut = launchOptions?[.shortcutItem] as? UIApplicationShortcutItem,
           let url = urlForShortcut(shortcut) {
            Self.pendingDeepLink = url
        }
        return true
    }

    func application(
        _ application: UIApplication,
        configurationForConnecting connectingSceneSession: UISceneSession,
        options: UIScene.ConnectionOptions
    ) -> UISceneConfiguration {
        if let shortcut = options.shortcutItem, let url = urlForShortcut(shortcut) {
            Self.pendingDeepLink = url
            Self.onShortcutURL?(url)
        }
        let config = UISceneConfiguration(name: nil, sessionRole: connectingSceneSession.role)
        config.delegateClass = IOSSceneDelegate.self
        return config
    }

    private func registerShortcuts(for application: UIApplication) {
        application.shortcutItems = [
            UIApplicationShortcutItem(
                type: "strategies",
                localizedTitle: "策略实况剧场",
                localizedSubtitle: "实时查看策略猎杀与盈利过程",
                icon: UIApplicationShortcutIcon(systemImageName: "scope")
            ),
            UIApplicationShortcutItem(
                type: "opportunities",
                localizedTitle: "操盘机会与跟单",
                localizedSubtitle: "查看异动依据并一键调参跟单",
                icon: UIApplicationShortcutIcon(systemImageName: "sparkles")
            ),
            UIApplicationShortcutItem(
                type: "news",
                localizedTitle: "AI 快讯时间线",
                localizedSubtitle: "查看 Agent 整理后的实时快讯",
                icon: UIApplicationShortcutIcon(systemImageName: "text.line.first.and.arrowtriangle.forward")
            ),
            UIApplicationShortcutItem(
                type: "shield",
                localizedTitle: "紧急风控台",
                localizedSubtitle: "锁仓拦截与全局急停",
                icon: UIApplicationShortcutIcon(systemImageName: "shield.lefthalf.filled")
            ),
        ]
    }

    fileprivate static func urlForShortcut(_ item: UIApplicationShortcutItem) -> URL? {
        switch item.type {
        case "strategies": return URL(string: "alphaloop://strategies")
        case "opportunities": return URL(string: "alphaloop://opportunities")
        case "news": return URL(string: "alphaloop://news")
        case "shield": return URL(string: "alphaloop://shield")
        default: return nil
        }
    }

    private func urlForShortcut(_ item: UIApplicationShortcutItem) -> URL? {
        Self.urlForShortcut(item)
    }
}

final class IOSSceneDelegate: NSObject, UIWindowSceneDelegate {
    func windowScene(
        _ windowScene: UIWindowScene,
        performActionFor shortcutItem: UIApplicationShortcutItem,
        completionHandler: @escaping (Bool) -> Void
    ) {
        if let url = IOSQuickActionsDelegate.urlForShortcut(shortcutItem) {
            IOSQuickActionsDelegate.pendingDeepLink = url
            IOSQuickActionsDelegate.onShortcutURL?(url)
            completionHandler(true)
        } else {
            completionHandler(false)
        }
    }
}

// MARK: - 6. Retina Performance Card Exporter (ImageRenderer + ShareSheet)

struct IOSPerformanceShareCardView: View {
    let modeLabel: String
    let equityText: String
    let pnlText: String
    let pnlPositive: Bool
    let openCount: Int
    let winRateText: String
    let timestampText: String
    var pnlColor: Color = IOSTheme.bull

    var body: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.md) {
            HStack {
                HStack(spacing: IOSSpacing.xs) {
                    RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        .fill(IOSTheme.accent)
                        .frame(width: 28, height: 28)
                        .overlay(
                            Image(systemName: "arrow.up.right")
                                .font(IOSTheme.bodyStrong)
                                .foregroundStyle(IOSTheme.onAccent)
                        )
                    Text("ALPHALOOP")
                        .font(IOSTheme.cardTitle)
                        .foregroundStyle(IOSTheme.platinum)
                }
                Spacer()
                Text(modeLabel)
                    .font(IOSTheme.monoLabel)
                    .padding(.horizontal, IOSSpacing.xs)
                    .padding(.vertical, IOSSpacing.xxs)
                    .background(IOSTheme.accent.opacity(0.18))
                    .foregroundStyle(IOSTheme.accent)
                    .clipShape(Capsule())
            }

            VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                Text("ACCOUNT EQUITY")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
                Text(equityText)
                    .font(IOSTheme.heroNumber)
                    .foregroundStyle(IOSTheme.platinum)
                    .monospacedDigit()
            }

            HStack(spacing: IOSSpacing.sm) {
                statBox("盈亏 P&L", pnlText, pnlColor)
                statBox("活跃持仓", "\(openCount)", IOSTheme.text)
                statBox("胜率", winRateText, IOSTheme.accent)
            }

            HStack {
                Text("AlphaLoop Quantitative Terminal · iOS")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
                Spacer()
                Text(timestampText)
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }
        }
        .padding(IOSSpacing.lg)
        .frame(width: 360)
        .background(IOSTheme.background)
        .overlay(
            RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
                .stroke(IOSTheme.accent.opacity(0.4), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
    }

    private func statBox(_ title: String, _ value: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
            Text(title).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.textMuted)
            Text(value)
                .font(IOSTheme.mono)
                .foregroundStyle(color)
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(IOSSpacing.sm)
        .background(IOSTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
    }
}

@MainActor
enum IOSPerformanceCardExporter {
    static func renderPNG(
        modeLabel: String,
        equityText: String,
        pnlText: String,
        pnlPositive: Bool,
        openCount: Int,
        winRateText: String,
        pnlColor: Color? = nil
    ) -> URL? {
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd HH:mm"
        let view = IOSPerformanceShareCardView(
            modeLabel: modeLabel,
            equityText: equityText,
            pnlText: pnlText,
            pnlPositive: pnlPositive,
            openCount: openCount,
            winRateText: winRateText,
            timestampText: df.string(from: Date()),
            pnlColor: pnlColor ?? (pnlPositive ? IOSTheme.bull : IOSTheme.bear)
        )
        let renderer = ImageRenderer(content: view)
        renderer.scale = 3.0
        guard let image = renderer.uiImage, let data = image.pngData() else { return nil }
        let outURL = FileManager.default.temporaryDirectory.appendingPathComponent("AlphaLoop-Snapshot.png")
        try? data.write(to: outURL, options: .atomic)
        return outURL
    }
}

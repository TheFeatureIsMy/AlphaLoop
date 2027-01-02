import SwiftUI

struct IOSRootView: View {
    @State private var env: IOSAppEnvironment
    @State private var authState: AuthState
    @State private var settings = SettingsState.shared
    @Environment(\.scenePhase) private var scenePhase

    @State private var didBootstrap = false
    @State private var isBiometricLocked = false
    @State private var unlockError: String?
    @State private var isUnlocking = false

    init() {
        let mockMode: Bool = {
            #if DEBUG
            return UserDefaults.standard.bool(forKey: "uiTestMockMode")
            #else
            return false
            #endif
        }()
        _env = State(initialValue: IOSAppEnvironment(isUITestMockMode: mockMode))
        _authState = State(initialValue: AuthState(authenticated: mockMode))
    }

    var body: some View {
        ZStack {
            IOSTheme.background.ignoresSafeArea()

            if authState.isAuthenticated {
                mainTabs
                    .id(settings.language)
                    .environment(settings)
                    .transition(.opacity)
            } else {
                IOSLoginView(authState: authState, env: env)
                    .id(settings.language)
                    .transition(.opacity)
            }

            if let target = env.modeTransitionTarget {
                IOSModeSwitchCurtainView(targetMode: target)
                    .zIndex(20)
                    .transition(.opacity)
            }

            if authState.isAuthenticated && env.privacyBlurEnabled && scenePhase != .active {
                privacyShield
                    .zIndex(30)
            }

            if authState.isAuthenticated && isBiometricLocked {
                biometricLockView
                    .zIndex(40)
            }
        }
        .overlay(alignment: .top) {
            if let toast = env.toastMessage {
                HStack(spacing: IOSSpacing.xs) {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundStyle(IOSTheme.bull)
                    Text(toast)
                        .font(IOSTheme.bodyStrong)
                        .foregroundStyle(IOSTheme.text)
                        .multilineTextAlignment(.leading)
                }
                .iosFrostedSurface(cornerRadius: 99, padding: IOSSpacing.sm)
                .padding(.horizontal, IOSSpacing.lg)
                .padding(.top, IOSSpacing.sm)
                .transition(.move(edge: .top).combined(with: .opacity))
                .allowsHitTesting(false)
                .accessibilityIdentifier("global-toast")
            }
        }
        .sheet(item: $env.activeSheet) { sheet in
            sheetContent(sheet)
                .iosFrostedSheet()
        }
        .tint(IOSTheme.text)
        .preferredColorScheme(env.appearanceMode.colorScheme)
        .task { await bootstrap() }
        .onOpenURL { url in
            env.handleDeepLink(url)
        }
        .onChange(of: authState.isAuthenticated) { _, isAuthed in
            handleAuthChange(isAuthed)
        }
        .onChange(of: scenePhase) { _, phase in
            handleScenePhase(phase)
        }
        .onReceive(NotificationCenter.default.publisher(for: .alphaLoopSessionExpired)) { _ in
            guard !env.isUITestMockMode else { return }
            env.stopRealtime()
            env.isSessionAuthenticated = false
            authState.logout()
        }
    }

    // MARK: - Three-Tab Cockpit Shell (Pulse / Unified Strategies / Risk Shield)

    private var mainTabs: some View {
        TabView(selection: $env.selectedTab) {
            ForEach(IOSTab.allCases) { tab in
                NavigationStack(path: env.pathBinding(for: tab)) {
                    rootView(for: tab)
                        .navigationDestination(for: IOSRoute.self) { route in
                            routeView(route)
                        }
                }
                .tabItem {
                    Label(tab.title, systemImage: tab.systemImage)
                }
                .toolbarBackground(.ultraThinMaterial, for: .tabBar)
                .tag(tab)
            }
        }
        .tint(IOSTheme.text)
    }

    @ViewBuilder
    private func rootView(for tab: IOSTab) -> some View {
        switch tab {
        case .pulse:
            IOSPulseView(env: env)
        case .strategies:
            IOSStrategyArenaView(env: env)
        case .shield:
            IOSShieldView(env: env)
        }
    }

    @ViewBuilder
    private func routeView(_ route: IOSRoute) -> some View {
        switch route {
        case .symbol(let inspection):
            IOSSymbolDetailView(env: env, inspection: inspection)
        case .signalDetail(let signalId):
            IOSSignalDetailView(env: env, signalId: signalId)
        case .positionDetail(let target):
            IOSPositionDetailView(env: env, target: target)
        case .strategyDetail(let deployment):
            IOSStrategyDetailView(env: env, deployment: deployment)
        case .opportunities(let segment):
            IOSOpportunitiesView(env: env, initialSegment: segment)
        case .strategyReplay:
            IOSStrategyReplayView(env: env)
        }
    }

    @ViewBuilder
    private func sheetContent(_ sheet: IOSSheet) -> some View {
        switch sheet {
        case .profile:
            IOSProfileSheet(env: env, authState: authState)
        case .follow(let draft):
            IOSFollowExecutionSheet(env: env, draft: draft)
        case .alertEditor(let symbol, let referencePrice):
            IOSAlertEditorSheet(env: env, symbol: symbol, referencePrice: referencePrice)
        case .journalTag(let trade):
            IOSJournalTagSheet(trade: trade, env: env)
        }
    }

    // MARK: - Privacy & Biometric Shields

    private var privacyShield: some View {
        ZStack {
            Rectangle().fill(.ultraThinMaterial).ignoresSafeArea()
            IOSTheme.background.opacity(0.76).ignoresSafeArea()
            VStack(spacing: IOSSpacing.sm) {
                Image(systemName: "shield.lefthalf.filled")
                    .font(.system(size: 36, weight: .light))
                    .foregroundStyle(IOSTheme.text)
                Text("AlphaLoop")
                    .font(IOSTheme.cardTitle)
                    .foregroundStyle(IOSTheme.text)
                Text(L10n.zh("资产信息已隐藏", en: "Asset details hidden"))
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
        }
        .accessibilityIdentifier("privacy-matte-shield")
    }

    private var biometricLockView: some View {
        ZStack {
            Rectangle().fill(.ultraThinMaterial).ignoresSafeArea()
            IOSTheme.background.opacity(0.84).ignoresSafeArea()
            VStack(spacing: IOSSpacing.lg) {
                Image(systemName: "faceid")
                    .font(.system(size: 42, weight: .light))
                    .foregroundStyle(IOSTheme.text)
                Text(L10n.zh("生物识别锁定", en: "Biometric Lock"))
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                Text(L10n.zh("验证身份以查看账户态势与交易控制", en: "Authenticate to access account and trading controls"))
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .multilineTextAlignment(.center)
                if let unlockError {
                    IOSStatusBanner(message: unlockError, kind: .warning)
                }
                Button {
                    Task { await unlockBiometric() }
                } label: {
                    Text(isUnlocking ? L10n.IOS.loading : L10n.zh("Face ID / Touch ID 解锁", en: "Unlock with Face ID / Touch ID"))
                }
                .buttonStyle(.iosPrimary)
                .disabled(isUnlocking)
            }
            .padding(IOSSpacing.xl)
        }
    }

    // MARK: - Lifecycle

    private func bootstrap() async {
        guard !didBootstrap else { return }
        didBootstrap = true

        if env.isUITestMockMode {
            authState.mockLogin()
            env.isSessionAuthenticated = true
            return
        }

        SettingsState.shared.configure(client: env.client)
        await authState.restoreSession(client: env.client)
        env.isSessionAuthenticated = authState.isAuthenticated

        if authState.isAuthenticated {
            if env.biometricLaunchLock {
                isBiometricLocked = true
            }
            env.startRealtimeIfAuthenticated()
            env.consumePendingDeepLinks()
            _ = await env.notificationManager.requestAuthorization()
        }
    }

    private func handleAuthChange(_ isAuthed: Bool) {
        env.isSessionAuthenticated = isAuthed
        if isAuthed {
            if !env.isUITestMockMode {
                settings.configure(client: env.client)
            }
            if env.biometricLaunchLock && !env.isUITestMockMode {
                isBiometricLocked = true
            }
            env.startRealtimeIfAuthenticated()
            env.consumePendingDeepLinks()
            if !env.isUITestMockMode {
                Task { _ = await env.notificationManager.requestAuthorization() }
            }
        } else {
            env.stopRealtime()
            isBiometricLocked = false
            unlockError = nil
            env.activeSheet = nil
            for tab in IOSTab.allCases { env.popToRoot(in: tab) }
            if !env.isUITestMockMode {
                Task { await env.liveActivityManager.stopAll() }
            }
        }
    }

    private func handleScenePhase(_ phase: ScenePhase) {
        guard !env.isUITestMockMode else { return }
        switch phase {
        case .background:
            env.stopRealtime()
            IOSBackgroundRefresh.scheduleNext()
        case .active:
            if authState.isAuthenticated {
                env.startRealtimeIfAuthenticated()
                env.consumePendingDeepLinks()
            }
        default:
            break
        }
    }

    private func unlockBiometric() async {
        guard !isUnlocking else { return }
        isUnlocking = true
        unlockError = nil
        let result = await env.biometricAuthenticate(reason: L10n.zh("解锁 AlphaLoop 量化终端", en: "Unlock AlphaLoop Terminal"))
        isUnlocking = false
        switch result {
        case .success:
            isBiometricLocked = false
        case .failure(let error):
            unlockError = error.localizedDescription
        }
    }
}

import SwiftUI

struct IOSRootView: View {
    @Environment(\.scenePhase) private var scenePhase

    @State private var env = IOSAppEnvironment()
    @State private var authState = AuthState(authenticated: false)
    @State private var booting = true
    @State private var isBiometricLocked = false
    @State private var unlockError: String?

    var body: some View {
        ZStack {
            Group {
                if booting {
                    ZStack {
                        IOSTheme.backgroundView
                        VStack(spacing: 14) {
                            ALVectorIcon(kind: .alphaHex, size: 36, lineWidth: 2, color: IOSTheme.accent)
                            ProgressView().tint(IOSTheme.accent)
                            Text("恢复会话…")
                                .font(IOSTheme.mono)
                                .foregroundStyle(IOSTheme.textSecondary)
                        }
                    }
                } else if authState.isAuthenticated {
                    if isBiometricLocked {
                        biometricLockScreen
                    } else {
                        mainTabs
                    }
                } else {
                    IOSLoginView(authState: authState, env: env)
                }
            }

            // OKX / Binance Style Branded Mode Switch Curtain
            if let targetMode = env.modeTransitionTarget {
                IOSModeSwitchCurtainView(targetMode: targetMode)
                    .zIndex(50)
            }

            // Native iOS App Switcher Privacy Blur Shield
            if authState.isAuthenticated && env.privacyBlurEnabled && scenePhase != .active {
                ZStack {
                    Rectangle().fill(.ultraThinMaterial).ignoresSafeArea()
                    VStack(spacing: 12) {
                        ALVectorIcon(kind: .shieldCheck, size: 42, lineWidth: 2.0, color: IOSTheme.accent)
                        Text("ALPHALOOP")
                            .font(.system(size: 16, weight: .heavy, design: .rounded))
                            .tracking(1.4)
                            .foregroundStyle(IOSTheme.platinum)
                        Text("资产数据隐私保护中")
                            .font(IOSTheme.monoLabel)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }
                .transition(.opacity)
                .zIndex(60)
            }
        }
        .tint(env.accountMode.accentColor)
        .preferredColorScheme(.dark)
        .onOpenURL { url in
            env.handleDeepLink(url)
        }
        .sheet(isPresented: $env.showProfileSheet) {
            IOSProfileSheet(env: env, authState: authState)
        }
        .sheet(item: $env.inspectedSymbol) { inspection in
            IOSSymbolDetailView(env: env, inspection: inspection)
                .presentationDragIndicator(.visible)
        }
        .sheet(item: $env.followOpportunityDraft) { draft in
            IOSFollowExecutionSheet(env: env, draft: draft)
                .presentationDragIndicator(.visible)
        }
        .onChange(of: authState.isAuthenticated) { _, authed in
            if authed {
                env.startRealtimeIfAuthenticated()
                Task { await env.notificationManager.refreshStatus() }
                if let pending = IOSQuickActionsDelegate.pendingDeepLink {
                    IOSQuickActionsDelegate.pendingDeepLink = nil
                    env.handleDeepLink(pending)
                }
            } else {
                env.stopRealtime()
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active {
                if authState.isAuthenticated {
                    env.startRealtimeIfAuthenticated()
                }
                if let pending = IOSQuickActionsDelegate.pendingDeepLink {
                    IOSQuickActionsDelegate.pendingDeepLink = nil
                    env.handleDeepLink(pending)
                }
            } else if phase == .background {
                env.stopRealtime()
                IOSBackgroundRefresh.scheduleNext()
            }
        }
        .task {
            await authState.restoreSession(client: env.client)
            #if DEBUG
            if !authState.isAuthenticated,
               let email = UserDefaults.standard.string(forKey: "autoLoginEmail"),
               let password = UserDefaults.standard.string(forKey: "autoLoginPassword") {
                await authState.login(email: email, password: password, client: env.client)
            }
            #endif
            if authState.isAuthenticated {
                env.startRealtimeIfAuthenticated()
                await env.notificationManager.refreshStatus()
                if env.biometricLaunchLock {
                    isBiometricLocked = true
                }
                if let pending = IOSQuickActionsDelegate.pendingDeepLink {
                    IOSQuickActionsDelegate.pendingDeepLink = nil
                    env.handleDeepLink(pending)
                }
            }
            booting = false
        }
    }

    // Native 4-Tab Bar (automatically renders as iOS 26 floating Liquid Glass TabBar under Xcode 26 SDK)
    private var mainTabs: some View {
        TabView(selection: $env.selectedTab) {
            IOSPulseView(env: env)
                .tabItem { Label(IOSTab.pulse.title, systemImage: IOSTab.pulse.systemImage) }
                .tag(IOSTab.pulse)

            IOSStrategyArenaView(env: env)
                .tabItem { Label(IOSTab.strategies.title, systemImage: IOSTab.strategies.systemImage) }
                .tag(IOSTab.strategies)

            IOSOpportunitiesView(env: env)
                .tabItem { Label(IOSTab.opportunities.title, systemImage: IOSTab.opportunities.systemImage) }
                .badge(env.unreadSignalsCount)
                .tag(IOSTab.opportunities)

            IOSShieldView(env: env)
                .tabItem { Label(IOSTab.shield.title, systemImage: IOSTab.shield.systemImage) }
                .tag(IOSTab.shield)
        }
    }

    private var biometricLockScreen: some View {
        ZStack {
            IOSTheme.backgroundView
            VStack(spacing: 18) {
                ALVectorIcon(kind: .lockVault, size: 46, lineWidth: 1.9, color: IOSTheme.accent)
                Text("AlphaLoop 已锁定")
                    .font(IOSTheme.title)
                    .foregroundStyle(IOSTheme.text)
                Text("验证 Face ID / 设备密码以继续查看持仓与风控")
                    .font(IOSTheme.captionText)
                    .foregroundStyle(IOSTheme.textSecondary)
                    .multilineTextAlignment(.center)
                if let unlockError {
                    Text(unlockError)
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.bear)
                }
                Button {
                    Task { await attemptUnlock() }
                } label: {
                    Label("解锁终端", systemImage: "lock.open.fill")
                        .font(.system(size: 15, weight: .bold))
                        .padding(.horizontal, 28)
                        .padding(.vertical, 13)
                        .background(IOSTheme.accent)
                        .foregroundStyle(IOSTheme.onAccent)
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                }
            }
            .padding(28)
        }
        .task { await attemptUnlock() }
    }

    private func attemptUnlock() async {
        unlockError = nil
        switch await IOSBiometricGate.authenticate(reason: "解锁 AlphaLoop 量化交易终端") {
        case .success:
            isBiometricLocked = false
        case .failure(let err):
            unlockError = err.localizedDescription
        }
    }
}

import SwiftUI

struct IOSRootView: View {
    @State private var env = IOSAppEnvironment()
    @State private var authState = AuthState(authenticated: false)
    @State private var booting = true
    @State private var isBiometricLocked = false
    @State private var unlockError: String?

    var body: some View {
        Group {
            if booting {
                ZStack {
                    IOSTheme.backgroundView
                    VStack(spacing: 14) {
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
        .tint(env.accountMode.accentColor)
        .preferredColorScheme(.dark)
        .sheet(isPresented: $env.showProfileSheet) {
            IOSProfileSheet(env: env, authState: authState)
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
            if authState.isAuthenticated && env.biometricLaunchLock {
                isBiometricLocked = true
            }
            booting = false
        }
    }

    private var mainTabs: some View {
        TabView(selection: $env.selectedTab) {
            IOSPulseView(env: env)
                .tabItem { Label(IOSTab.pulse.title, systemImage: IOSTab.pulse.systemImage) }
                .tag(IOSTab.pulse)

            IOSSignalsView(env: env)
                .tabItem { Label(IOSTab.signals.title, systemImage: IOSTab.signals.systemImage) }
                .badge(env.unreadSignalsCount)
                .tag(IOSTab.signals)

            IOSTradeView(env: env)
                .tabItem { Label(IOSTab.trade.title, systemImage: IOSTab.trade.systemImage) }
                .tag(IOSTab.trade)

            IOSShieldView(env: env)
                .tabItem { Label(IOSTab.shield.title, systemImage: IOSTab.shield.systemImage) }
                .tag(IOSTab.shield)
        }
    }

    private var biometricLockScreen: some View {
        ZStack {
            IOSTheme.backgroundView
            VStack(spacing: 18) {
                Image(systemName: "faceid")
                    .font(.system(size: 48, weight: .light))
                    .foregroundStyle(IOSTheme.accent)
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

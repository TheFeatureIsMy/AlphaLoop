import SwiftUI

/// Native Apple iOS Settings Sheet (Top-right Avatar Entry):
/// - Houses low-frequency account/tenant info, Adaptive Appearance (OLED Dark / System / Daylight),
///   Security & Face ID, Passive Dynamic Island, Push Notifications, and Diagnostics drill-down.
struct IOSProfileSheet: View {
    @Bindable var env: IOSAppEnvironment
    @Bindable var authState: AuthState

    @State private var settings = SettingsState.shared
    @State private var tenant: TenantInfo?
    @State private var tenantLoaded = false

    private var initials: String {
        let raw = authState.user?.name.trimmingCharacters(in: .whitespacesAndNewlines) ?? "AL"
        let parts = raw.split(separator: " ")
        if parts.count >= 2, let f = parts.first?.first, let l = parts.last?.first {
            return "\(f)\(l)".uppercased()
        }
        return String(raw.prefix(2)).uppercased()
    }

    var body: some View {
        NavigationStack {
            List {
                // 1. Account & Tenant Identity
                Section(L10n.IOS.accountAndTenant) {
                    HStack(spacing: IOSSpacing.sm) {
                        Circle()
                            .fill(IOSTheme.surfaceElevated)
                            .frame(width: 48, height: 48)
                            .overlay(
                                Text(initials)
                                    .font(.system(size: 17, weight: .bold))
                                    .foregroundStyle(IOSTheme.text)
                            )

                        VStack(alignment: .leading, spacing: 2) {
                            Text(authState.user?.name ?? "AlphaLoop Quant")
                                .font(IOSTheme.cardTitle)
                                .foregroundStyle(IOSTheme.text)
                            if let email = authState.user?.email, !email.isEmpty {
                                Text(email)
                                    .font(IOSTheme.captionText)
                                    .foregroundStyle(IOSTheme.textSecondary)
                            }
                            Text(tenant.map { "\($0.name) · \($0.role.uppercased())" } ?? (tenantLoaded ? L10n.IOS.unboundTenant : L10n.zh("同步账户中…", en: "Syncing…")))
                                .font(.system(size: 12))
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                    }
                    .padding(.vertical, 4)
                    .listRowBackground(IOSTheme.card)
                }

                // 2. Display & Trading Preferences (Including Adaptive OLED Dark / System / Daylight Light)
                Section(L10n.zh("外观与交易偏好", en: "Appearance & Trading")) {
                    HStack(spacing: IOSSpacing.sm) {
                        IOSSettingsIconTile(systemImage: "circle.lefthalf.filled", tint: IOSTheme.textMuted)
                        Picker(L10n.zh("外观主题", en: "Appearance"), selection: $env.appearanceMode) {
                            ForEach(IOSAppearanceMode.allCases) { mode in
                                Text(mode.label).tag(mode)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    HStack(spacing: IOSSpacing.sm) {
                        IOSSettingsIconTile(systemImage: "arrow.up.arrow.down", tint: IOSTheme.bull)
                        Picker(L10n.zh("涨跌配色", en: "Price Colors"), selection: $env.priceColorConvention) {
                            ForEach(IOSPriceColorConvention.allCases) { conv in
                                Text(conv.label).tag(conv)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    HStack(spacing: IOSSpacing.sm) {
                        IOSSettingsIconTile(systemImage: "globe", tint: IOSTheme.info)
                        Picker(L10n.zh("界面语言", en: "Language"), selection: $settings.language) {
                            Text("简体中文").tag(Language.zhCN)
                            Text("English").tag(Language.enUS)
                        }
                    }
                    .listRowBackground(IOSTheme.card)
                }

                // 3. Security & Privacy
                Section(L10n.zh("安全与隐私保护", en: "Security & Privacy")) {
                    Toggle(isOn: $env.biometricLaunchLock) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "faceid", tint: IOSTheme.bull)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.zh("启动时 Face ID 解锁", en: "Face ID on Launch"))
                                    .font(IOSTheme.bodyText)
                                Text(L10n.zh("打开 App 时验证生物识别身份", en: "Authenticate before viewing portfolio"))
                                    .font(.system(size: 11))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    Toggle(isOn: $env.biometricLiveGate) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "lock.shield.fill", tint: IOSTheme.warning)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.zh("实盘操作二次验证", en: "Face ID for Live Actions"))
                                    .font(IOSTheme.bodyText)
                                Text(L10n.zh("实盘跟单、平仓与解除锁仓需 Face ID", en: "Required for live execution & unlock"))
                                    .font(.system(size: 11))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    Toggle(isOn: $env.privacyBlurEnabled) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "eye.slash.fill", tint: IOSTheme.info)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.zh("切后台自动模糊遮罩", en: "App Switcher Privacy Blur"))
                                    .font(IOSTheme.bodyText)
                                Text(L10n.zh("防止多任务预览泄露资产净值", en: "Hide balances in app switcher"))
                                    .font(.system(size: 11))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)
                }

                // 4. Native iOS Platform Capabilities
                Section(L10n.IOS.iosNativeCapabilities) {
                    Toggle(isOn: $env.autoLiveActivityEnabled) {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "platter.filled.top.iphone", tint: IOSTheme.textMuted)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.zh("自动同步灵动岛", en: "Automatic Dynamic Island"))
                                    .font(IOSTheme.bodyText)
                                Text(L10n.zh("有持仓或风控预警时自动展示，平仓后自动收起", en: "Shows automatically with open positions or risk alerts"))
                                    .font(.system(size: 11))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    HStack(spacing: IOSSpacing.sm) {
                        IOSSettingsIconTile(systemImage: "bell.badge.fill", tint: IOSTheme.riskDanger)
                        Text(L10n.zh("时效性风控推送", en: "Time-Sensitive Alerts"))
                            .font(IOSTheme.bodyText)
                        Spacer()
                        if env.notificationManager.authorizationStatus == .authorized {
                            Text(L10n.zh("已开启", en: "Enabled"))
                                .font(IOSTheme.captionText)
                                .foregroundStyle(IOSTheme.bull)
                        } else {
                            Button(L10n.zh("开启", en: "Enable")) {
                                Task { _ = await env.notificationManager.requestAuthorization() }
                            }
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.info)
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    HStack(spacing: IOSSpacing.sm) {
                        IOSSettingsIconTile(systemImage: "square.grid.2x2.fill", tint: IOSTheme.info)
                        Text(L10n.zh("主屏小组件与 Siri", en: "Widgets & Siri"))
                            .font(IOSTheme.bodyText)
                        Spacer()
                        Text(L10n.zh("已就绪", en: "Ready"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textMuted)
                    }
                    .listRowBackground(IOSTheme.card)
                }

                // 5. Server Diagnostics & Web Workbench
                Section {
                    NavigationLink {
                        IOSDiagnosticsSettingsView(env: env)
                    } label: {
                        HStack(spacing: IOSSpacing.sm) {
                            IOSSettingsIconTile(systemImage: "server.rack", tint: IOSTheme.textMuted)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(L10n.zh("高级与连接诊断", en: "Advanced & Server"))
                                    .font(IOSTheme.bodyText)
                                    .foregroundStyle(IOSTheme.text)
                                Text(env.apiBaseURL.host ?? env.apiBaseURL.absoluteString)
                                    .font(.system(size: 12))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                    }
                    .listRowBackground(IOSTheme.card)

                    if let webURL = URL(string: IOSConfig.webAppURLString) {
                        Link(destination: webURL) {
                            HStack(spacing: IOSSpacing.sm) {
                                IOSSettingsIconTile(systemImage: "macbook", tint: IOSTheme.textMuted)
                                Text(L10n.zh("前往 Web 策略工作台", en: "Open Web Workbench"))
                                    .font(IOSTheme.bodyText)
                                    .foregroundStyle(IOSTheme.text)
                                Spacer()
                                Image(systemName: "arrow.up.right")
                                    .font(.system(size: 11, weight: .semibold))
                                    .foregroundStyle(IOSTheme.textMuted)
                            }
                        }
                        .listRowBackground(IOSTheme.card)
                    }
                }

                // 6. Sign Out
                Section {
                    Button(role: .destructive) {
                        env.stopRealtime()
                        env.dismissSheet()
                        authState.logout()
                    } label: {
                        HStack {
                            Spacer()
                            Text(L10n.zh("退出当前账户", en: "Sign Out"))
                                .font(IOSTheme.bodyStrong)
                            Spacer()
                        }
                    }
                    .listRowBackground(IOSTheme.card)
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(IOSTheme.background)
            .tint(IOSTheme.text)
            .navigationTitle(L10n.IOS.settings)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(L10n.IOS.done) { env.dismissSheet() }
                        .font(IOSTheme.bodyStrong)
                }
            }
            .task {
                do {
                    tenant = try await APIAuth(client: env.client).getTenant()
                } catch {
                    tenant = nil
                }
                tenantLoaded = true
                if !env.isUITestMockMode {
                    await env.notificationManager.refreshStatus()
                }
            }
        }
    }
}

private struct IOSDiagnosticsSettingsView: View {
    @Bindable var env: IOSAppEnvironment
    @State private var serverDraft = ""
    @State private var pingResult: String?
    @State private var pinging = false
    @State private var urlFeedback: String?

    var body: some View {
        Form {
            Section(L10n.zh("服务端节点", en: "Server Endpoint")) {
                HStack(spacing: IOSSpacing.xs) {
                    Button(L10n.zh("生产环境", en: "Production")) { applyPreset(IOSConfig.productionURLString) }
                        .buttonStyle(.bordered)
                    Button(L10n.zh("本机开发", en: "Local Dev")) { applyPreset(IOSConfig.localDevURLString) }
                        .buttonStyle(.bordered)
                }
                TextField("https://api.novspaceai.xyz", text: $serverDraft)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .font(IOSTheme.codeMono)
                HStack {
                    Button(L10n.zh("应用地址", en: "Apply")) { applyPreset(serverDraft) }
                    Spacer()
                    Button(pinging ? L10n.zh("检测中…", en: "Testing…") : L10n.zh("连通性检测", en: "Ping")) {
                        Task { await testConnection() }
                    }
                    .disabled(pinging)
                }
                if let urlFeedback {
                    Text(urlFeedback).font(IOSTheme.captionText).foregroundStyle(IOSTheme.bull)
                }
                if let pingResult {
                    Text(pingResult).font(IOSTheme.captionText).foregroundStyle(IOSTheme.textSecondary)
                }
            }
            .listRowBackground(IOSTheme.card)

            Section(L10n.zh("运行诊断", en: "Diagnostics")) {
                LabeledContent(L10n.zh("实时通道", en: "WebSocket"), value: env.realtimeSocket.state.rawValue)
                LabeledContent(L10n.zh("灵动岛状态", en: "Live Activity"), value: env.liveActivityManager.isActive ? L10n.IOS.enabled : L10n.IOS.disabled)
                Button(L10n.zh("发送测试通知", en: "Send Test Notification")) {
                    IOSHaptics.orderSuccess()
                    env.notificationManager.postLocalNotification(
                        title: "AlphaLoop 通知通道正常",
                        body: "实时信号与后台风控巡检已连接。",
                        deepLink: "alphaloop://pulse"
                    )
                }
            }
            .listRowBackground(IOSTheme.card)
        }
        .scrollContentBackground(.hidden)
        .background(IOSTheme.background)
        .navigationTitle(L10n.zh("高级与连接诊断", en: "Diagnostics"))
        .navigationBarTitleDisplayMode(.inline)
        .task { serverDraft = env.apiBaseURL.absoluteString }
    }

    private func applyPreset(_ raw: String) {
        serverDraft = raw
        if env.updateServerURL(raw) {
            urlFeedback = L10n.zh("已切换到 \(env.apiBaseURL.absoluteString)", en: "Switched to \(env.apiBaseURL.absoluteString)")
            pingResult = nil
        } else {
            urlFeedback = L10n.zh("请输入有效的 http:// 或 https:// 地址", en: "Invalid URL")
        }
    }

    private func testConnection() async {
        pinging = true
        if env.isUITestMockMode {
            pingResult = "✓ Stub \(L10n.IOS.enabled)"
        } else {
            let ok = await LiveNetworkClient.isBackendReachable(baseURL: env.apiBaseURL, timeout: 4)
            pingResult = ok ? "✓ /health 连接正常" : "✕ 无法连通 \(env.apiBaseURL.absoluteString)"
        }
        pinging = false
    }
}

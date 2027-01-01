import SwiftUI

struct IOSProfileSheet: View {
    @Bindable var env: IOSAppEnvironment
    @Bindable var authState: AuthState

    @State private var settings = SettingsState.shared
    @State private var tenant: TenantInfo?
    @State private var tenantLoaded = false
    @State private var serverDraft = ""
    @State private var pingResult: String?
    @State private var pinging = false
    @State private var urlFeedback: String?

    var body: some View {
        NavigationStack {
            Form {
                Section(L10n.IOS.accountAndTenant) {
                    if let user = authState.user {
                        LabeledContent(L10n.zh("用户", en: "User"), value: user.name)
                        if let email = user.email, !email.isEmpty {
                            LabeledContent(L10n.zh("邮箱", en: "Email"), value: email)
                        }
                    }
                    if let tenant {
                        LabeledContent(L10n.zh("租户", en: "Tenant"), value: tenant.name)
                        LabeledContent(L10n.zh("角色", en: "Role"), value: tenant.role.uppercased())
                        LabeledContent(L10n.zh("套餐", en: "Plan"), value: (tenant.plan ?? "free").uppercased())
                    } else {
                        Text(tenantLoaded ? L10n.IOS.unboundTenant : L10n.zh("正在同步租户信息…", en: "Syncing tenant…"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                Section(L10n.zh("服务端连接（即时生效，免重启）", en: "Server Endpoint")) {
                    HStack(spacing: IOSSpacing.xs) {
                        Button(L10n.zh("生产环境", en: "Production")) { applyPreset(IOSConfig.productionURLString) }
                            .buttonStyle(.bordered)
                            .tint(env.apiBaseURL.absoluteString == IOSConfig.productionURLString ? IOSTheme.accent : IOSTheme.textSecondary)
                        Button(L10n.zh("本机开发", en: "Local Dev")) { applyPreset(IOSConfig.localDevURLString) }
                            .buttonStyle(.bordered)
                            .tint(env.apiBaseURL.absoluteString == IOSConfig.localDevURLString ? IOSTheme.accent : IOSTheme.textSecondary)
                    }
                    TextField("https://api.novspaceai.xyz", text: $serverDraft)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .font(IOSTheme.mono)
                    HStack {
                        Button(L10n.zh("立即切换", en: "Apply")) { applyPreset(serverDraft) }
                        Spacer()
                        Button(pinging ? L10n.zh("检测中…", en: "Testing…") : L10n.zh("测试连通性", en: "Ping")) {
                            Task { await testConnection() }
                        }
                        .disabled(pinging)
                    }
                    if let urlFeedback {
                        Text(urlFeedback).font(IOSTheme.captionText).foregroundStyle(IOSTheme.riskSafe)
                    }
                    if let pingResult {
                        Text(pingResult).font(IOSTheme.captionText).foregroundStyle(IOSTheme.textSecondary)
                    }
                }

                Section(L10n.zh("安全护盾", en: "Security")) {
                    Toggle(L10n.zh("启动时要求 Face ID 解锁", en: "Require Face ID on launch"), isOn: $env.biometricLaunchLock)
                    Toggle(L10n.zh("实盘下单/平仓强制 Face ID", en: "Face ID for live orders/close"), isOn: $env.biometricLiveGate)
                    Toggle(L10n.zh("多任务切换自动隐藏资产（哑光遮罩）", en: "Matte privacy shield on multitasking"), isOn: $env.privacyBlurEnabled)
                }

                Section(L10n.IOS.iosNativeCapabilities) {
                    HStack {
                        Text(L10n.zh("本地告警与信号通知", en: "Local push notifications"))
                            .font(IOSTheme.bodyText)
                        Spacer()
                        Text(env.notificationManager.authorizationStatus == .authorized ? L10n.zh("已开启", en: "On") : L10n.zh("未开启", en: "Off"))
                            .font(IOSTheme.captionText)
                            .foregroundStyle(env.notificationManager.authorizationStatus == .authorized ? IOSTheme.riskSafe : IOSTheme.textSecondary)
                    }
                    if env.notificationManager.authorizationStatus != .authorized {
                        Button(L10n.zh("开启 iOS 系统通知权限", en: "Enable Notifications")) {
                            Task { _ = await env.notificationManager.requestAuthorization() }
                        }
                    } else {
                        Button(L10n.zh("发送一条本地通知测试", en: "Send Test Notification")) {
                            IOSHaptics.orderSuccess()
                            env.notificationManager.postLocalNotification(
                                title: "AlphaLoop 原生通知已就绪",
                                body: "WSS 实时信号与后台风控巡检将通过系统横幅提醒你。",
                                deepLink: "alphaloop://pulse"
                            )
                        }
                    }
                    LabeledContent("Siri / Shortcuts", value: L10n.zh("已注册快捷指令", en: "Registered"))
                    LabeledContent(L10n.IOS.liveActivity, value: env.liveActivityManager.isActive ? L10n.IOS.enabled : L10n.IOS.disabled)
                    LabeledContent(L10n.zh("实时通道状态", en: "Realtime"), value: env.realtimeSocket.state.rawValue)
                    LabeledContent(L10n.zh("视觉引擎", en: "Design System"), value: "Obsidian Amber · HIG Matte")
                }

                Section(L10n.zh("偏好设置", en: "Preferences")) {
                    Picker(L10n.zh("涨跌配色", en: "Price Colors"), selection: $env.priceColorConvention) {
                        ForEach(IOSPriceColorConvention.allCases) { conv in
                            Text(conv.label).tag(conv)
                        }
                    }
                    .pickerStyle(.segmented)

                    Picker(L10n.zh("界面语言", en: "Language"), selection: $settings.language) {
                        Text("中文").tag(Language.zhCN)
                        Text("English").tag(Language.enUS)
                    }
                    .pickerStyle(.segmented)
                }

                Section(L10n.zh("桌面工作台功能", en: "Desktop Workbench")) {
                    if let webURL = URL(string: IOSConfig.webAppURLString) {
                        Link(destination: webURL) {
                            Label(L10n.zh("前往 Web 端编辑策略 / 画布 / 租户管理", en: "Open Web Workbench"), systemImage: "safari")
                                .font(IOSTheme.bodyText)
                        }
                    }
                }

                Section {
                    Button(L10n.zh("退出登录", en: "Sign Out"), role: .destructive) {
                        env.stopRealtime()
                        env.dismissSheet()
                        authState.logout()
                    }
                }
            }
            .font(IOSTheme.bodyText)
            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .tint(env.accountMode.accentColor)
            .navigationTitle(L10n.IOS.settings)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(L10n.IOS.done) { env.dismissSheet() }
                        .font(IOSTheme.bodyStrong)
                }
            }
            .task {
                serverDraft = env.apiBaseURL.absoluteString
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

    private func applyPreset(_ raw: String) {
        serverDraft = raw
        if env.updateServerURL(raw) {
            urlFeedback = L10n.zh("已即时切换到 \(env.apiBaseURL.absoluteString)", en: "Switched to \(env.apiBaseURL.absoluteString)")
            pingResult = nil
        } else {
            urlFeedback = L10n.zh("URL 格式无效，请输入 http:// 或 https:// 开头", en: "Invalid URL — use http:// or https://")
        }
    }

    private func testConnection() async {
        pinging = true
        if env.isUITestMockMode {
            pingResult = "✓ Stub \(L10n.IOS.enabled)"
        } else {
            let ok = await LiveNetworkClient.isBackendReachable(baseURL: env.apiBaseURL, timeout: 4)
            pingResult = ok ? "✓ 后端 /health 连接正常" : "✕ 无法连通 \(env.apiBaseURL.absoluteString)"
        }
        pinging = false
    }
}

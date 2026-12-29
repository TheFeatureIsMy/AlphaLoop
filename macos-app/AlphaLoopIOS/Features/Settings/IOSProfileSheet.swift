import SwiftUI

struct IOSProfileSheet: View {
    @Bindable var env: IOSAppEnvironment
    @Bindable var authState: AuthState

    @Environment(\.dismiss) private var dismiss
    @State private var settings = SettingsState.shared
    @State private var tenant: TenantInfo?
    @State private var serverDraft: String = ""
    @State private var pingResult: String?
    @State private var pinging = false
    @State private var urlFeedback: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("账户与租户") {
                    if let user = authState.user {
                        LabeledContent("用户", value: user.name)
                        if let email = user.email, !email.isEmpty {
                            LabeledContent("邮箱", value: email)
                        }
                    }
                    if let tenant {
                        LabeledContent("租户", value: tenant.name)
                        LabeledContent("角色", value: tenant.role.uppercased())
                        LabeledContent("套餐", value: (tenant.plan ?? "free").uppercased())
                    } else {
                        Text("正在同步租户信息…")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("服务端连接（即时生效，免重启）") {
                    HStack(spacing: 8) {
                        Button("生产环境") { applyPreset(IOSConfig.productionURLString) }
                            .buttonStyle(.bordered)
                            .tint(env.apiBaseURL.absoluteString == IOSConfig.productionURLString ? IOSTheme.accent : .secondary)
                        Button("本机开发") { applyPreset(IOSConfig.localDevURLString) }
                            .buttonStyle(.bordered)
                            .tint(env.apiBaseURL.absoluteString == IOSConfig.localDevURLString ? IOSTheme.accent : .secondary)
                    }
                    TextField("https://api.novspaceai.xyz", text: $serverDraft)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .font(IOSTheme.mono)
                    HStack {
                        Button("立即切换") { applyPreset(serverDraft) }
                        Spacer()
                        Button(pinging ? "检测中…" : "测试连通性") {
                            Task { await testConnection() }
                        }
                        .disabled(pinging)
                    }
                    if let urlFeedback {
                        Text(urlFeedback).font(.caption).foregroundStyle(IOSTheme.bull)
                    }
                    if let pingResult {
                        Text(pingResult).font(.caption).foregroundStyle(.secondary)
                    }
                }

                Section("安全护盾") {
                    Toggle("启动时要求 Face ID 解锁", isOn: $env.biometricLaunchLock)
                    Toggle("实盘下单/平仓强制 Face ID", isOn: $env.biometricLiveGate)
                    Toggle("多任务切换自动高斯模糊资产", isOn: $env.privacyBlurEnabled)
                }

                Section("iOS 原生能力") {
                    HStack {
                        Text("本地告警与信号通知")
                        Spacer()
                        Text(env.notificationManager.authorizationStatus == .authorized ? "已开启" : "未开启")
                            .font(.caption)
                            .foregroundStyle(env.notificationManager.authorizationStatus == .authorized ? IOSTheme.bull : .secondary)
                    }
                    if env.notificationManager.authorizationStatus != .authorized {
                        Button("开启 iOS 系统通知权限") {
                            Task { _ = await env.notificationManager.requestAuthorization() }
                        }
                    } else {
                        Button("发送一条本地通知测试") {
                            IOSHaptics.orderSuccess()
                            env.notificationManager.postLocalNotification(
                                title: "AlphaLoop 原生通知已就绪",
                                body: "WSS 实时信号与后台风控巡检将通过系统横幅提醒你。",
                                deepLink: "alphaloop://pulse"
                            )
                        }
                    }
                    LabeledContent("Siri / 快捷指令", value: "已注册 3 条语音指令")
                    LabeledContent("桌面长按菜单", value: "策略实况 · 机会 · AI快讯 · 风控")
                    LabeledContent("实时通道状态", value: env.realtimeSocket.state.rawValue)
                    LabeledContent("灵动岛实况", value: env.liveActivityManager.isActive ? "运行中" : "未开启")
                    LabeledContent("视觉引擎", value: "iOS 26 原生 Liquid Glass")
                }

                Section("偏好设置") {
                    Picker("涨跌配色", selection: $env.priceColorConvention) {
                        ForEach(IOSPriceColorConvention.allCases) { conv in
                            Text(conv.label).tag(conv)
                        }
                    }
                    .pickerStyle(.segmented)

                    Picker("界面语言", selection: $settings.language) {
                        Text("中文").tag(Language.zhCN)
                        Text("English").tag(Language.enUS)
                    }
                    .pickerStyle(.segmented)
                }

                Section("桌面工作台功能") {
                    if let webURL = URL(string: IOSConfig.webAppURLString) {
                        Link(destination: webURL) {
                            Label("前往 Web 端编辑策略 / 画布 / 租户管理", systemImage: "safari")
                        }
                    }
                }

                Section {
                    Button("退出登录", role: .destructive) {
                        dismiss()
                        authState.logout()
                    }
                }
            }
            .navigationTitle("设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .task {
                serverDraft = env.apiBaseURL.absoluteString
                tenant = try? await APIAuth(client: env.client).getTenant()
            }
        }
    }

    private func applyPreset(_ raw: String) {
        serverDraft = raw
        if env.updateServerURL(raw) {
            urlFeedback = "已即时切换到 \(env.apiBaseURL.absoluteString)"
            pingResult = nil
        } else {
            urlFeedback = "URL 格式无效，请输入 http:// 或 https:// 开头"
        }
    }

    private func testConnection() async {
        pinging = true
        let ok = await LiveNetworkClient.isBackendReachable(baseURL: env.apiBaseURL, timeout: 4)
        pingResult = ok ? "✓ 后端 /health 连接正常" : "✕ 无法连通 \(env.apiBaseURL.absoluteString)"
        pinging = false
    }
}

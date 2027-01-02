import SwiftUI

/// Flagship consumer-grade Login Screen matching our geometric 3-blade vector AppIcon.
/// Developer server endpoint controls are cleanly tucked behind a subtle footer sheet trigger.
struct IOSLoginView: View {
    @Bindable var authState: AuthState
    @Bindable var env: IOSAppEnvironment

    @State private var email = ""
    @State private var password = ""
    @State private var showServerSheet = false
    @State private var customURL = ""
    @State private var urlError: String?
    @FocusState private var focusedField: Field?

    private enum Field { case email, password }

    private var canSubmit: Bool {
        !authState.isLoading && !email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !password.isEmpty
    }

    var body: some View {
        ZStack {
            IOSTheme.backgroundView(modeAccent: IOSTheme.accent)

            ScrollView(showsIndicators: false) {
                VStack(spacing: IOSSpacing.xl) {
                    brandIdentity
                        .padding(.top, 56)

                    // Unified Apple-style translucent credential box
                    VStack(spacing: 0) {
                        HStack(spacing: IOSSpacing.sm) {
                            Image(systemName: "envelope")
                                .font(.system(size: 15, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                                .frame(width: 22)
                            TextField(L10n.zh("账号邮箱", en: "Email address"), text: $email)
                                .textContentType(.emailAddress)
                                .keyboardType(.emailAddress)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .font(IOSTheme.bodyText)
                                .foregroundStyle(IOSTheme.text)
                                .focused($focusedField, equals: .email)
                                .submitLabel(.next)
                                .onSubmit { focusedField = .password }
                        }
                        .padding(.horizontal, IOSSpacing.md)
                        .frame(height: 54)

                        IOSHairlineDivider()
                            .padding(.leading, 50)

                        HStack(spacing: IOSSpacing.sm) {
                            Image(systemName: "lock")
                                .font(.system(size: 15, weight: .medium))
                                .foregroundStyle(IOSTheme.textMuted)
                                .frame(width: 22)
                            SecureField(L10n.zh("登录密码", en: "Password"), text: $password)
                                .textContentType(.password)
                                .font(IOSTheme.bodyText)
                                .foregroundStyle(IOSTheme.text)
                                .focused($focusedField, equals: .password)
                                .submitLabel(.go)
                                .onSubmit {
                                    if canSubmit { triggerLogin() }
                                }
                        }
                        .padding(.horizontal, IOSSpacing.md)
                        .frame(height: 54)
                    }
                    .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.lg, style: .continuous)
                            .stroke(IOSTheme.border, lineWidth: 0.75)
                    )

                    if let error = authState.errorMessage {
                        IOSStatusBanner(message: error, kind: .error)
                    }

                    Button {
                        triggerLogin()
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if authState.isLoading {
                                ProgressView().tint(IOSTheme.onAccent)
                            }
                            Text(authState.isLoading ? L10n.zh("正在验证身份…", en: "Signing in…") : L10n.zh("进入 AlphaLoop", en: "Sign In"))
                                .font(IOSTheme.cardTitle)
                        }
                        .foregroundStyle(IOSTheme.onAccent)
                        .frame(maxWidth: .infinity)
                        .frame(height: 52)
                        .background(
                            LinearGradient(
                                colors: [Color(hex: "F6D07A"), IOSTheme.accent],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            ),
                            in: Capsule()
                        )
                        .opacity(canSubmit ? 1.0 : 0.42)
                    }
                    .buttonStyle(.iosCardPress)
                    .disabled(!canSubmit)

                    // Discreet footer server config trigger (keeps Login clean & consumer-grade)
                    Button {
                        customURL = env.apiBaseURL.absoluteString
                        urlError = nil
                        showServerSheet = true
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "network")
                                .font(.system(size: 11, weight: .medium))
                            Text(env.apiBaseURL.host ?? env.apiBaseURL.absoluteString)
                                .font(IOSTheme.monoLabel)
                            Image(systemName: "chevron.right")
                                .font(.system(size: 9, weight: .semibold))
                        }
                        .foregroundStyle(IOSTheme.textMuted)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                    }
                    .buttonStyle(.plain)
                    .padding(.top, IOSSpacing.sm)
                }
                .padding(.horizontal, IOSSpacing.lg)
                .padding(.bottom, IOSSpacing.xxl)
            }
        }
        .sheet(isPresented: $showServerSheet) {
            serverConfigSheet
                .iosFrostedSheet()
                .presentationDetents([.medium])
        }
    }

    private var brandIdentity: some View {
        VStack(spacing: IOSSpacing.md) {
            // Precision vector emblem echoing our 3-blade momentum AppIcon
            ZStack {
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [Color(hex: "161922"), Color(hex: "090B0F")],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 20, style: .continuous)
                            .stroke(Color.white.opacity(0.14), lineWidth: 0.75)
                    )
                    .shadow(color: IOSTheme.accent.opacity(0.16), radius: 22, x: 0, y: 10)

                HStack(alignment: .bottom, spacing: 7) {
                    VStack(spacing: 5) {
                        Circle()
                            .fill(Color.white)
                            .frame(width: 7, height: 7)
                        Capsule()
                            .fill(Color.white.opacity(0.36))
                            .frame(width: 9, height: 20)
                    }
                    Capsule()
                        .fill(Color.white.opacity(0.76))
                        .frame(width: 9, height: 30)
                    Capsule()
                        .fill(
                            LinearGradient(
                                colors: [Color(hex: "F6D07A"), Color(hex: "D4942A")],
                                startPoint: .top,
                                endPoint: .bottom
                            )
                        )
                        .frame(width: 9, height: 40)
                }
            }
            .frame(width: 76, height: 76)

            VStack(spacing: 6) {
                Text("AlphaLoop")
                    .font(.system(size: 30, weight: .bold))
                    .tracking(-0.5)
                    .foregroundStyle(IOSTheme.text)
                Text(L10n.zh("全天候 AI 量化资产驾驶舱", en: "Autonomous Quant Command Companion"))
                    .font(IOSTheme.bodyText)
                    .foregroundStyle(IOSTheme.textSecondary)
            }
        }
    }

    private var serverConfigSheet: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: IOSSpacing.md) {
                HStack(spacing: IOSSpacing.xs) {
                    presetPill(L10n.zh("生产环境", en: "Production"), url: IOSConfig.productionURLString)
                    presetPill(L10n.zh("本机开发", en: "Local Dev"), url: IOSConfig.localDevURLString)
                }

                TextField("https://api.novspaceai.xyz", text: $customURL)
                    .font(IOSTheme.mono)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .padding(.horizontal, IOSSpacing.sm)
                    .frame(height: 46)
                    .background(IOSTheme.card, in: RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: IOSRadius.md, style: .continuous)
                            .stroke(IOSTheme.border, lineWidth: 0.75)
                    )

                if let urlError {
                    Text(urlError)
                        .font(IOSTheme.captionText)
                        .foregroundStyle(IOSTheme.riskDanger)
                }

                Button {
                    if env.updateServerURL(customURL) {
                        urlError = nil
                        showServerSheet = false
                    } else {
                        urlError = L10n.zh("请输入有效的 http:// 或 https:// 地址", en: "Enter a valid http:// or https:// URL")
                    }
                } label: {
                    Text(L10n.IOS.apply)
                }
                .buttonStyle(.iosPrimary)

                Spacer()
            }
            .padding(IOSSpacing.lg)
            .navigationTitle(L10n.zh("服务器节点", en: "Server Endpoint"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(L10n.IOS.close) { showServerSheet = false }
                }
            }
        }
    }

    private func presetPill(_ label: String, url: String) -> some View {
        let active = env.apiBaseURL.absoluteString == url
        return Button {
            customURL = url
            _ = env.updateServerURL(url)
            urlError = nil
        } label: {
            Text(label)
                .font(IOSTheme.bodyStrong)
                .frame(maxWidth: .infinity, minHeight: 42)
                .background(active ? IOSTheme.accent.opacity(0.18) : IOSTheme.card, in: Capsule())
                .foregroundStyle(active ? IOSTheme.accent : IOSTheme.textSecondary)
                .overlay(Capsule().stroke(active ? IOSTheme.accent.opacity(0.45) : IOSTheme.hairline, lineWidth: 0.75))
        }
        .buttonStyle(.plain)
    }

    private func triggerLogin() {
        focusedField = nil
        Task { await authState.login(email: email, password: password, client: env.client) }
    }
}

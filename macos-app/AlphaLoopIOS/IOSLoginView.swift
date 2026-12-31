import SwiftUI

struct IOSLoginView: View {
    @Bindable var authState: AuthState
    @Bindable var env: IOSAppEnvironment

    @State private var email = ""
    @State private var password = ""
    @State private var showServerEditor = false
    @State private var customURL = ""
    @State private var urlError: String?

    var body: some View {
        ZStack {
            IOSTheme.backgroundView
            ScrollView {
                VStack(alignment: .leading, spacing: IOSSpacing.lg) {
                    brandHeader
                    heroCopy

                    VStack(spacing: IOSSpacing.md) {
                        field(L10n.zh("邮箱", en: "Email")) {
                            TextField("you@example.com", text: $email)
                                .textContentType(.emailAddress)
                                .keyboardType(.emailAddress)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                        field(L10n.zh("密码", en: "Password")) {
                            SecureField("••••••••", text: $password)
                                .textContentType(.password)
                        }
                    }
                    .iosCard()

                    if let error = authState.errorMessage {
                        IOSStatusBanner(message: error, kind: .error)
                    }

                    Button {
                        Task { await authState.login(email: email, password: password, client: env.client) }
                    } label: {
                        HStack(spacing: IOSSpacing.xs) {
                            if authState.isLoading { ProgressView().tint(IOSTheme.onAccent) }
                            Text(authState.isLoading ? L10n.zh("登录中…", en: "Signing in…") : L10n.zh("登录", en: "Sign In"))
                                .font(IOSTheme.cardTitle)
                        }
                    }
                    .buttonStyle(.iosPrimary)
                    .disabled(authState.isLoading || email.isEmpty || password.isEmpty)

                    serverCard
                }
                .padding(IOSSpacing.lg)
            }
        }
        .onAppear { customURL = env.apiBaseURL.absoluteString }
    }

    private var brandHeader: some View {
        HStack(spacing: IOSSpacing.sm) {
            RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                .fill(IOSTheme.accent)
                .frame(width: 44, height: 44)
                .overlay(
                    Image(systemName: "arrow.up.right")
                        .font(IOSTheme.cardTitle)
                        .foregroundStyle(IOSTheme.onAccent)
                )
            VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                Text("ALPHALOOP")
                    .font(IOSTheme.cardTitle)
                    .tracking(1)
                    .foregroundStyle(IOSTheme.text)
                Text("MOBILE COMMAND COMPANION")
                    .font(IOSTheme.monoLabel)
                    .foregroundStyle(IOSTheme.textMuted)
            }
            Spacer()
        }
        .padding(.top, IOSSpacing.xl)
    }

    private var heroCopy: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            Text(L10n.zh("登录交易终端", en: "Sign in to Terminal"))
                .font(IOSTheme.title)
                .foregroundStyle(IOSTheme.text)
            Text(L10n.zh("10 秒掌握态势 · 30 秒审批信号 · 3 秒风控止损", en: "Pulse in 10s · Signals in 30s · Risk shield in 3s"))
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.textSecondary)
        }
    }

    private var serverCard: some View {
        VStack(alignment: .leading, spacing: IOSSpacing.sm) {
            HStack {
                VStack(alignment: .leading, spacing: IOSSpacing.xxs) {
                    IOSSectionLabel(text: "Server Endpoint")
                    Text(env.apiBaseURL.absoluteString)
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .lineLimit(1)
                }
                Spacer()
                Button(showServerEditor ? L10n.zh("收起", en: "Hide") : L10n.zh("切换", en: "Change")) {
                    withAnimation { showServerEditor.toggle() }
                }
                .font(IOSTheme.bodyStrong)
                .foregroundStyle(IOSTheme.accent)
                .frame(minHeight: 44)
            }

            if showServerEditor {
                HStack(spacing: IOSSpacing.xs) {
                    presetButton(L10n.zh("生产环境", en: "Production"), url: IOSConfig.productionURLString)
                    presetButton(L10n.zh("本机开发", en: "Local Dev"), url: IOSConfig.localDevURLString)
                }
                HStack(spacing: IOSSpacing.xs) {
                    TextField("https://api.novspaceai.xyz", text: $customURL)
                        .font(IOSTheme.mono)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .padding(.horizontal, IOSSpacing.sm)
                        .frame(minHeight: 44)
                        .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    Button(L10n.IOS.apply) {
                        if env.updateServerURL(customURL) {
                            urlError = nil
                            showServerEditor = false
                        } else {
                            urlError = L10n.zh("请输入有效的 http:// 或 https:// 地址", en: "Enter a valid http:// or https:// URL")
                        }
                    }
                    .font(IOSTheme.bodyStrong)
                    .frame(minHeight: 44)
                    .padding(.horizontal, IOSSpacing.sm)
                    .background(IOSTheme.accent.opacity(0.16), in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                    .foregroundStyle(IOSTheme.accent)
                }
                if let urlError {
                    Text(urlError).font(IOSTheme.captionText).foregroundStyle(IOSTheme.riskDanger)
                }
            }
        }
        .iosCard()
    }

    private func presetButton(_ label: String, url: String) -> some View {
        let active = env.apiBaseURL.absoluteString == url
        return Button {
            customURL = url
            _ = env.updateServerURL(url)
            urlError = nil
        } label: {
            Text(label)
                .font(IOSTheme.mono)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(active ? IOSTheme.accent.opacity(0.18) : IOSTheme.surface)
                .foregroundStyle(active ? IOSTheme.accent : IOSTheme.textSecondary)
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        .stroke(active ? IOSTheme.accent.opacity(0.5) : IOSTheme.border, lineWidth: 1)
                )
                .clipShape(RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    private func field<Content: View>(_ label: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: IOSSpacing.xs) {
            IOSSectionLabel(text: label)
            content()
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .padding(.horizontal, IOSSpacing.sm)
                .frame(minHeight: 44)
                .background(IOSTheme.surface, in: RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: IOSRadius.sm, style: .continuous)
                        .stroke(IOSTheme.border, lineWidth: 1)
                )
        }
    }
}

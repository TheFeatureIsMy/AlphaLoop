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
                VStack(alignment: .leading, spacing: 22) {
                    HStack(spacing: 10) {
                        RoundedRectangle(cornerRadius: 10)
                            .fill(IOSTheme.accent)
                            .frame(width: 40, height: 40)
                            .overlay(
                                Image(systemName: "arrow.up.right")
                                    .font(.system(size: 18, weight: .bold))
                                    .foregroundStyle(IOSTheme.onAccent)
                            )
                        VStack(alignment: .leading, spacing: 1) {
                            Text("ALPHALOOP")
                                .font(.system(size: 18, weight: .heavy, design: .rounded))
                                .tracking(0.6)
                                .foregroundStyle(IOSTheme.text)
                            Text("MOBILE COMMAND COMPANION")
                                .font(IOSTheme.monoLabel)
                                .foregroundStyle(IOSTheme.textMuted)
                        }
                        Spacer()
                    }
                    .padding(.top, 28)

                    VStack(alignment: .leading, spacing: 6) {
                        Text("登录交易终端")
                            .font(IOSTheme.title)
                            .foregroundStyle(IOSTheme.text)
                        Text("10 秒掌握态势 · 30 秒审批信号 · 3 秒风控止损")
                            .font(IOSTheme.bodyText)
                            .foregroundStyle(IOSTheme.textSecondary)
                    }

                    VStack(spacing: 14) {
                        field("邮箱") {
                            TextField("you@example.com", text: $email)
                                .textContentType(.emailAddress)
                                .keyboardType(.emailAddress)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                        field("密码") {
                            SecureField("••••••••", text: $password)
                                .textContentType(.password)
                        }
                    }
                    .iosCard()

                    if let error = authState.errorMessage {
                        Text(error)
                            .font(IOSTheme.mono)
                            .foregroundStyle(IOSTheme.bear)
                            .iosCard(accentBorder: IOSTheme.bear.opacity(0.4), padding: 12)
                    }

                    Button {
                        Task { await authState.login(email: email, password: password, client: env.client) }
                    } label: {
                        HStack(spacing: 8) {
                            if authState.isLoading { ProgressView().tint(IOSTheme.onAccent) }
                            Text(authState.isLoading ? "登录中…" : "登录")
                                .font(.system(size: 16, weight: .bold))
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 14)
                        .background(IOSTheme.accent)
                        .foregroundStyle(IOSTheme.onAccent)
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                    }
                    .disabled(authState.isLoading || email.isEmpty || password.isEmpty)
                    .opacity(authState.isLoading || email.isEmpty || password.isEmpty ? 0.5 : 1)

                    serverCard
                }
                .padding(22)
            }
        }
        .onAppear {
            customURL = env.apiBaseURL.absoluteString
        }
    }

    private var serverCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    IOSSectionLabel(text: "Server Endpoint")
                    Text(env.apiBaseURL.absoluteString)
                        .font(IOSTheme.mono)
                        .foregroundStyle(IOSTheme.textSecondary)
                        .lineLimit(1)
                }
                Spacer()
                Button(showServerEditor ? "收起" : "切换") {
                    withAnimation { showServerEditor.toggle() }
                }
                .font(IOSTheme.mono)
                .foregroundStyle(IOSTheme.accent)
            }

            if showServerEditor {
                HStack(spacing: 8) {
                    presetButton("生产环境", url: IOSConfig.productionURLString)
                    presetButton("本机开发", url: IOSConfig.localDevURLString)
                }
                HStack(spacing: 8) {
                    TextField("https://api.novspaceai.xyz", text: $customURL)
                        .font(IOSTheme.mono)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 9)
                        .background(IOSTheme.surface)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                    Button("应用") {
                        if env.updateServerURL(customURL) {
                            urlError = nil
                            showServerEditor = false
                        } else {
                            urlError = "请输入有效的 http:// 或 https:// 地址"
                        }
                    }
                    .font(.system(size: 13, weight: .bold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .background(IOSTheme.accent.opacity(0.18))
                    .foregroundStyle(IOSTheme.accent)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
                if let urlError {
                    Text(urlError).font(IOSTheme.monoLabel).foregroundStyle(IOSTheme.bear)
                }
            }
        }
        .iosCard(padding: 12)
    }

    private func presetButton(_ label: String, url: String) -> some View {
        let active = env.apiBaseURL.absoluteString == url
        return Button {
            customURL = url
            _ = env.updateServerURL(url)
            urlError = nil
        } label: {
            Text(label)
                .font(IOSTheme.monoLabel)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(active ? IOSTheme.accent.opacity(0.2) : IOSTheme.surface)
                .foregroundStyle(active ? IOSTheme.accent : IOSTheme.textSecondary)
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(active ? IOSTheme.accent.opacity(0.5) : IOSTheme.border, lineWidth: 1)
                )
                .clipShape(RoundedRectangle(cornerRadius: 8))
        }
    }

    private func field<Content: View>(_ label: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            IOSSectionLabel(text: label)
            content()
                .font(IOSTheme.bodyText)
                .foregroundStyle(IOSTheme.text)
                .padding(.horizontal, 12)
                .padding(.vertical, 12)
                .background(IOSTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(IOSTheme.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }
}

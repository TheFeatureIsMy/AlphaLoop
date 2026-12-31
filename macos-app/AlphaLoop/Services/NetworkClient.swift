// NetworkClient.swift — 双模式网络客户端
// MockNetworkClient: 模拟数据 + 随机延迟
// LiveNetworkClient: 真实 URLSession 请求（FastAPI detail 解析、单飞刷新、401 会话失效通知）

import Foundation
import Security
import SwiftUI

// MARK: - Environment Key for NetworkClient
private struct NetworkClientKey: EnvironmentKey {
    static let defaultValue: any NetworkClientProtocol = LiveNetworkClient()
}

extension EnvironmentValues {
    var networkClient: any NetworkClientProtocol {
        get { self[NetworkClientKey.self] }
        set { self[NetworkClientKey.self] = newValue }
    }
}


// MARK: - Default mock-free overloads (for real API calls that never fall back to mock data)

extension NetworkClientProtocol {
    func get<T: Decodable>(_ endpoint: String) async throws -> T {
        try await get(endpoint) { () -> T in fatalError("MockNetworkClient has no mock for \(endpoint). Real API calls require LiveNetworkClient.") }
    }

    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?) async throws -> T {
        try await post(endpoint, body: body) { () -> T in fatalError("MockNetworkClient has no mock for \(endpoint). Real API calls require LiveNetworkClient.") }
    }

    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String]) async throws -> T {
        try await postForm(endpoint, formFields: formFields) { () -> T in fatalError("MockNetworkClient has no mock for \(endpoint). Real API calls require LiveNetworkClient.") }
    }

    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?) async throws -> T {
        try await put(endpoint, body: body) { () -> T in fatalError("MockNetworkClient has no mock for \(endpoint). Real API calls require LiveNetworkClient.") }
    }

    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?) async throws -> T {
        try await patch(endpoint, body: body) { () -> T in fatalError("MockNetworkClient has no mock for \(endpoint). Real API calls require LiveNetworkClient.") }
    }

    func delete(_ endpoint: String) async throws {
        try await delete(endpoint) {}
    }
}

// MARK: - API 错误
enum APIError: Error, LocalizedError {
    case invalidURL
    case httpError(statusCode: Int, message: String)
    case decodingError(Error)
    case networkError(Error)

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "Invalid URL"
        case .httpError(let code, let msg): return "HTTP \(code): \(msg)"
        case .decodingError(let err): return "Decode error: \(err.localizedDescription)"
        case .networkError(let err): return "Network error: \(err.localizedDescription)"
        }
    }

    /// Clean message for direct UI display (parses FastAPI `detail`, never dumps raw JSON).
    var userFacingMessage: String {
        switch self {
        case .invalidURL:
            return "无效的请求地址"
        case .httpError(let code, let msg):
            let trimmed = msg.trimmingCharacters(in: .whitespacesAndNewlines)
            if trimmed.isEmpty { return "请求失败 (HTTP \(code))" }
            return trimmed
        case .decodingError:
            return "数据解析失败，请稍后重试"
        case .networkError:
            return "网络连接失败，请检查网络或服务器地址"
        }
    }

    static func message(for error: Error) -> String {
        if let apiError = error as? APIError {
            return apiError.userFacingMessage
        }
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain {
            return "网络连接失败，请检查网络或服务器地址"
        }
        let desc = error.localizedDescription.trimmingCharacters(in: .whitespacesAndNewlines)
        return desc.isEmpty ? "操作失败，请稍后重试" : desc
    }

    static func httpStatusCode(for error: Error) -> Int? {
        if case .httpError(let code, _) = error as? APIError { return code }
        return nil
    }

    /// Spec §7.1 entry point for FastAPI error detail extraction.
    static func parseDetailMessage(from data: Data, statusCode: Int) -> String {
        extractErrorMessage(from: data, statusCode: statusCode)
    }

    /// Extracts FastAPI `detail` (string or validation error array) or `message` from response body.
    static func extractErrorMessage(from data: Data, statusCode: Int) -> String {
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            if let detail = obj["detail"] as? String, !detail.isEmpty {
                return detail
            }
            if let items = obj["detail"] as? [[String: Any]], !items.isEmpty {
                let parts: [String] = items.compactMap { item -> String? in
                    guard let msg = item["msg"] as? String, !msg.isEmpty else { return nil }
                    if let loc = item["loc"] as? [Any] {
                        let names = loc.compactMap { $0 as? String }.filter { $0 != "body" && $0 != "query" && $0 != "path" }
                        if let field = names.last, !field.isEmpty {
                            return "\(field): \(msg)"
                        }
                    }
                    return msg
                }
                if !parts.isEmpty {
                    return parts.joined(separator: "; ")
                }
            }
            if let message = obj["message"] as? String, !message.isEmpty {
                return message
            }
        }
        let raw = (String(data: data, encoding: .utf8) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty { return "HTTP \(statusCode)" }
        return raw.count > 200 ? String(raw.prefix(200)) + "…" : raw
    }
}

extension Notification.Name {
    static let alphaLoopSessionExpired = Notification.Name("com.alphaloop.sessionExpired")
}

// MARK: - 单飞 Token 刷新协调器（并发 401 只触发一次刷新，失败只清理并广播一次）

actor TokenRefreshCoordinator {
    private var inFlight: Task<String, Error>?

    func token(
        failedToken: String?,
        currentToken: @escaping @Sendable () -> String?,
        performRefresh: @escaping @Sendable () async throws -> TokenResponse,
        onSuccess: @escaping @Sendable (TokenResponse) -> Void,
        onFailure: @escaping @Sendable () -> Void
    ) async throws -> String {
        if let current = currentToken(), !current.isEmpty, let failedToken, current != failedToken {
            return current
        }
        if let existing = inFlight {
            return try await existing.value
        }
        let task = Task<String, Error> {
            do {
                let response = try await performRefresh()
                onSuccess(response)
                return response.accessToken
            } catch {
                onFailure()
                throw error
            }
        }
        inFlight = task
        defer { inFlight = nil }
        return try await task.value
    }
}

// MARK: - 网络客户端协议
protocol NetworkClientProtocol: Sendable {
    var baseURL: URL { get }
    func get<T: Decodable>(_ endpoint: String, mock: @escaping @Sendable () -> T) async throws -> T
    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T
    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String], mock: @escaping @Sendable () -> T) async throws -> T
    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T
    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T
    func delete(_ endpoint: String, mock: @escaping @Sendable () -> Void) async throws
}

// MARK: - 模拟网络客户端
final class MockNetworkClient: NetworkClientProtocol, @unchecked Sendable {
    let baseURL: URL

    init(baseURL: URL = URL(string: "http://localhost:8000")!) {
        self.baseURL = baseURL
    }

    func get<T: Decodable>(_ endpoint: String, mock: @escaping @Sendable () -> T) async throws -> T {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        return mock()
    }

    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        return mock()
    }

    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String], mock: @escaping @Sendable () -> T) async throws -> T {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        return mock()
    }

    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        return mock()
    }

    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        return mock()
    }

    func delete(_ endpoint: String, mock: @escaping @Sendable () -> Void) async throws {
        try await Task.sleep(for: .milliseconds(Int.random(in: 200...500)))
        mock()
    }
}

// MARK: - 真实网络客户端
final class LiveNetworkClient: NetworkClientProtocol, @unchecked Sendable {
    let baseURL: URL
    let timeout: TimeInterval = 15
    private static let refreshCoordinator = TokenRefreshCoordinator()

    init(baseURL: URL = URL(string: "http://localhost:8000")!) {
        self.baseURL = baseURL
    }

    /// Synchronous-ish health check — returns true if backend responds within given timeout
    static func isBackendReachable(baseURL: URL = URL(string: "http://localhost:8000")!, timeout: TimeInterval = 2) async -> Bool {
        let url = baseURL.appendingPathComponent("health")
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        request.httpMethod = "GET"
        do {
            let (_, response) = try await URLSession.shared.data(for: request)
            if let http = response as? HTTPURLResponse, http.statusCode < 400 {
                return true
            }
            return false
        } catch {
            return false
        }
    }

    private func buildURL(_ endpoint: String) -> URL {
        if endpoint.contains("?") {
            let parts = endpoint.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)
            let path = String(parts[0])
            let query = parts.count > 1 ? String(parts[1]) : ""
            var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
            let basePath = components.path.hasSuffix("/") ? String(components.path.dropLast()) : components.path
            components.path = basePath + (path.hasPrefix("/") ? path : "/\(path)")
            // endpoint 的 query 段调用方已百分号编码，用 percentEncodedQuery 直接赋值，
            // 避免 .query setter 再编码一次（%2F → %252F）
            components.percentEncodedQuery = query.isEmpty ? nil : query
            return components.url!
        }
        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        let basePath = components.path.hasSuffix("/") ? String(components.path.dropLast()) : components.path
        let cleanEndpoint = endpoint.hasPrefix("/") ? String(endpoint.dropFirst()) : endpoint
        components.path = basePath + "/" + cleanEndpoint
        return components.url!
    }

    private func applyAuth(_ request: inout URLRequest) {
        if let token = KeychainService.accessToken, !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        } else {
            request.setValue(nil, forHTTPHeaderField: "Authorization")
        }
    }

    func get<T: Decodable>(_ endpoint: String, mock: @escaping @Sendable () -> T) async throws -> T {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "GET"
        request.timeoutInterval = timeout
        applyAuth(&request)
        return try await performRequest(request)
    }

    func post<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(&request)
        if let body {
            request.httpBody = try JSONEncoder().encode(body)
        }
        return try await performRequest(request)
    }

    func postForm<T: Decodable>(_ endpoint: String, formFields: [String: String], mock: @escaping @Sendable () -> T) async throws -> T {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        applyAuth(&request)
        let bodyString = formFields
            .map { key, value in
                "\(key.formURLEncoded)=\(value.formURLEncoded)"
            }
            .joined(separator: "&")
        request.httpBody = bodyString.data(using: .utf8)
        return try await performRequest(request)
    }

    func put<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "PUT"
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(&request)
        if let body {
            request.httpBody = try JSONEncoder().encode(body)
        }
        return try await performRequest(request)
    }

    func patch<T: Decodable>(_ endpoint: String, body: (any Encodable)?, mock: @escaping @Sendable () -> T) async throws -> T {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "PATCH"
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        applyAuth(&request)
        if let body {
            request.httpBody = try JSONEncoder().encode(body)
        }
        return try await performRequest(request)
    }

    func delete(_ endpoint: String, mock: @escaping @Sendable () -> Void) async throws {
        var request = URLRequest(url: buildURL(endpoint))
        request.httpMethod = "DELETE"
        request.timeoutInterval = timeout
        applyAuth(&request)
        _ = try await sendAuthorized(request)
    }

    private func canRefreshToken(for url: URL?) -> Bool {
        guard let path = url?.path else { return true }
        return !path.hasSuffix("auth/login") && !path.hasSuffix("auth/register") && !path.hasSuffix("auth/refresh")
    }

    private func rawData(for request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse else {
                throw APIError.networkError(URLError(.badServerResponse))
            }
            return (data, http)
        } catch let error as APIError {
            throw error
        } catch {
            throw APIError.networkError(error)
        }
    }

    private func refreshTokens(failedToken: String?) async throws {
        _ = try await Self.refreshCoordinator.token(
            failedToken: failedToken,
            currentToken: { KeychainService.accessToken },
            performRefresh: { [baseURL, timeout] in
                guard let refreshToken = KeychainService.refreshToken, !refreshToken.isEmpty else {
                    throw APIError.httpError(statusCode: 401, message: "登录已过期，请重新登录")
                }
                let url = baseURL.appendingPathComponent("auth/refresh")
                var request = URLRequest(url: url)
                request.httpMethod = "POST"
                request.setValue("application/json", forHTTPHeaderField: "Content-Type")
                request.timeoutInterval = timeout
                request.httpBody = try JSONEncoder().encode(["refresh_token": refreshToken])
                do {
                    let (data, response) = try await URLSession.shared.data(for: request)
                    guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                        let code = (response as? HTTPURLResponse)?.statusCode ?? 401
                        throw APIError.httpError(statusCode: code, message: "登录已过期，请重新登录")
                    }
                    return try JSONDecoder().decode(TokenResponse.self, from: data)
                } catch let error as APIError {
                    throw error
                } catch is DecodingError {
                    throw APIError.httpError(statusCode: 401, message: "登录已过期，请重新登录")
                } catch {
                    throw APIError.networkError(error)
                }
            },
            onSuccess: { response in
                KeychainService.accessToken = response.accessToken
                KeychainService.refreshToken = response.refreshToken
            },
            onFailure: {
                KeychainService.clear()
                NotificationCenter.default.post(name: .alphaLoopSessionExpired, object: nil)
            }
        )
    }

    private func sendAuthorized(_ request: URLRequest) async throws -> Data {
        var currentRequest = request
        let (data, http) = try await rawData(for: currentRequest)

        if http.statusCode == 401, KeychainService.refreshToken != nil, canRefreshToken(for: currentRequest.url) {
            let failedToken = currentRequest.value(forHTTPHeaderField: "Authorization")
                .map { String($0.dropFirst("Bearer ".count)) }
            try await refreshTokens(failedToken: failedToken)
            applyAuth(&currentRequest)
            let (retryData, retryHttp) = try await rawData(for: currentRequest)
            guard retryHttp.statusCode < 400 else {
                throw APIError.httpError(
                    statusCode: retryHttp.statusCode,
                    message: APIError.extractErrorMessage(from: retryData, statusCode: retryHttp.statusCode)
                )
            }
            return retryData
        }

        guard http.statusCode < 400 else {
            throw APIError.httpError(
                statusCode: http.statusCode,
                message: APIError.extractErrorMessage(from: data, statusCode: http.statusCode)
            )
        }
        return data
    }

    private func performRequest<T: Decodable>(_ request: URLRequest) async throws -> T {
        let data = try await sendAuthorized(request)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }
}

// MARK: - Token storage
// iOS: real Keychain so a relaunch keeps the session.
// macOS: in-memory (login is bypassed and unsigned SPM builds trigger prompts).
enum KeychainService {
#if os(iOS)
    private static let service = "com.alphaloop.auth"
    private static let accessAccount = "accessToken"
    private static let refreshAccount = "refreshToken"
    private static let lock = NSLock()
    nonisolated(unsafe) private static var _accessToken: String?
    nonisolated(unsafe) private static var _refreshToken: String?
    nonisolated(unsafe) private static var _loaded = false

    static var accessToken: String? {
        get { _read(accessAccount) }
        set { _write(newValue, account: accessAccount) }
    }

    static var refreshToken: String? {
        get { _read(refreshAccount) }
        set { _write(newValue, account: refreshAccount) }
    }

    static func clear() {
        accessToken = nil
        refreshToken = nil
    }

    private static func _read(_ account: String) -> String? {
        lock.lock()
        defer { lock.unlock() }
        loadIfNeededLocked()
        return account == accessAccount ? _accessToken : _refreshToken
    }

    private static func _write(_ value: String?, account: String) {
        lock.lock()
        defer { lock.unlock() }
        loadIfNeededLocked()
        if account == accessAccount { _accessToken = value } else { _refreshToken = value }
        if let value, !value.isEmpty {
            writeKeychain(value, account: account)
        } else {
            deleteKeychain(account: account)
        }
    }

    private static func loadIfNeededLocked() {
        guard !_loaded else { return }
        _loaded = true
        _accessToken = readKeychain(accessAccount)
        _refreshToken = readKeychain(refreshAccount)
    }

    private static func baseQuery(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
    }

    private static func readKeychain(_ account: String) -> String? {
        var query = baseQuery(account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private static func writeKeychain(_ value: String, account: String) {
        let data = Data(value.utf8)
        let query = baseQuery(account)
        let attributes: [String: Any] = [kSecValueData as String: data]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            var insert = query
            insert[kSecValueData as String] = data
            insert[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            SecItemAdd(insert as CFDictionary, nil)
        }
    }

    private static func deleteKeychain(account: String) {
        SecItemDelete(baseQuery(account) as CFDictionary)
    }
#else
    private static let lock = NSLock()
    nonisolated(unsafe) private static var _accessToken: String?
    nonisolated(unsafe) private static var _refreshToken: String?

    static var accessToken: String? {
        get { lock.lock(); defer { lock.unlock() }; return _accessToken }
        set { lock.lock(); defer { lock.unlock() }; _accessToken = newValue }
    }

    static var refreshToken: String? {
        get { lock.lock(); defer { lock.unlock() }; return _refreshToken }
        set { lock.lock(); defer { lock.unlock() }; _refreshToken = newValue }
    }

    static func clear() {
        accessToken = nil
        refreshToken = nil
    }
#endif
}

// MARK: - x-www-form-urlencoded 编码
private extension String {
    var formURLEncoded: String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return addingPercentEncoding(withAllowedCharacters: allowed) ?? self
    }
}

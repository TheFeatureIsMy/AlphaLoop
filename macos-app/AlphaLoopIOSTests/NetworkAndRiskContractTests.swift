import XCTest
@testable import AlphaLoopIOS

final class NetworkAndRiskContractTests: XCTestCase {
    func testFastAPIDetailStringExtraction() {
        let data = Data(#"{"detail":"Manual block active: new entries are blocked"}"#.utf8)
        let msg = APIError.extractErrorMessage(from: data, statusCode: 423)
        XCTAssertEqual(msg, "Manual block active: new entries are blocked")
        let err = APIError.httpError(statusCode: 423, message: msg)
        XCTAssertEqual(err.userFacingMessage, "Manual block active: new entries are blocked")
        XCTAssertEqual(APIError.httpStatusCode(for: err), 423)
    }

    func testFastAPIValidationArrayExtraction() {
        let body = """
        {"detail":[{"type":"missing","loc":["body","qty"],"msg":"Field required"},{"type":"value_error","loc":["body","side"],"msg":"Value error"}]}
        """
        let msg = APIError.extractErrorMessage(from: Data(body.utf8), statusCode: 422)
        XCTAssertEqual(msg, "qty: Field required; side: Value error")
    }

    func testExtractErrorMessageTruncatesNonJSONBody() {
        let long = String(repeating: "x", count: 500)
        let msg = APIError.extractErrorMessage(from: Data(long.utf8), statusCode: 502)
        XCTAssertEqual(msg.count, 201)
        XCTAssertTrue(msg.hasSuffix("…"))
    }

    func testActiveLocksDecodeIntegerTenantIDAndPartialGuards() throws {
        let json = """
        {
          "state": "locked",
          "emergency_locked": false,
          "guards": [{"id": "max_daily_loss", "label": "Daily Loss", "remaining_pct": 0.42, "status": "warning"}],
          "active_locks": [{"lock": "manual_block", "reason": "user blocked", "tenant_id": 7}]
        }
        """
        let overview = try JSONDecoder().decode(RiskOverviewBFFResponse.self, from: Data(json.utf8))
        XCTAssertEqual(overview.activeLocks.count, 1)
        XCTAssertEqual(overview.activeLocks.first?.tenantId, 7)
        XCTAssertTrue(overview.activeLocks.contains { $0.lock == "manual_block" })
        XCTAssertEqual(overview.guards.first?.key, "max_daily_loss")
        XCTAssertEqual(try XCTUnwrap(overview.guards.first?.remainingPct), 0.42, accuracy: 0.0001)
        XCTAssertEqual(overview.availableActions.count, 0)
    }

    func testTokenRefreshCoordinatorCoalescesConcurrentRefreshes() async throws {
        let coordinator = TokenRefreshCoordinator()
        let counter = RefreshCounter()
        let currentToken = TokenBox("expired-token")

        try await withThrowingTaskGroup(of: String.self) { group in
            for _ in 0..<12 {
                group.addTask {
                    try await coordinator.token(
                        failedToken: "expired-token",
                        currentToken: { currentToken.value },
                        performRefresh: {
                            try await Task.sleep(for: .milliseconds(50))
                            let n = await counter.increment()
                            return try JSONDecoder().decode(
                                TokenResponse.self,
                                from: Data("{\"access_token\":\"fresh-token\",\"refresh_token\":\"rt-\(n)\",\"token_type\":\"bearer\"}".utf8)
                            )
                        },
                        onSuccess: { resp in currentToken.set(resp.accessToken) },
                        onFailure: {}
                    )
                }
            }
            var results: [String] = []
            for try await token in group {
                results.append(token)
            }
            XCTAssertEqual(results.count, 12)
            XCTAssertTrue(results.allSatisfy { $0 == "fresh-token" })
        }
        let count = await counter.value
        XCTAssertEqual(count, 1, "Concurrent 401s must share a single refresh call")
    }

    func testTokenRefreshCoordinatorSkipsRefreshWhenTokenAlreadyRotated() async throws {
        let coordinator = TokenRefreshCoordinator()
        let counter = RefreshCounter()
        let token = try await coordinator.token(
            failedToken: "old-token",
            currentToken: { "already-new-token" },
            performRefresh: {
                _ = await counter.increment()
                throw APIError.httpError(statusCode: 500, message: "should not be called")
            },
            onSuccess: { _ in },
            onFailure: {}
        )
        XCTAssertEqual(token, "already-new-token")
        let count = await counter.value
        XCTAssertEqual(count, 0)
    }

    func testLanguagePersistsAndL10nIsThreadSafe() async {
        let original = UserDefaults.standard.string(forKey: SettingsState.languageDefaultsKey)
        defer {
            if let original {
                UserDefaults.standard.set(original, forKey: SettingsState.languageDefaultsKey)
            } else {
                UserDefaults.standard.removeObject(forKey: SettingsState.languageDefaultsKey)
            }
        }

        await MainActor.run {
            let settings = SettingsState()
            settings.language = .enUS
        }
        XCTAssertEqual(UserDefaults.standard.string(forKey: SettingsState.languageDefaultsKey), "en-US")
        let offMain = await Task.detached { () -> String in
            L10n.zh("平仓", en: "Close Position")
        }.value
        XCTAssertEqual(offMain, "Close Position")

        await MainActor.run {
            let restored = SettingsState()
            XCTAssertEqual(restored.language, .enUS)
        }
    }
}

private final class TokenBox: @unchecked Sendable {
    private let lock = NSLock()
    private var _value: String

    init(_ value: String) { self._value = value }

    var value: String {
        lock.lock()
        defer { lock.unlock() }
        return _value
    }

    func set(_ value: String) {
        lock.lock()
        _value = value
        lock.unlock()
    }
}

private actor RefreshCounter {
    private var count = 0

    func increment() -> Int {
        count += 1
        return count
    }

    var value: Int { count }
}

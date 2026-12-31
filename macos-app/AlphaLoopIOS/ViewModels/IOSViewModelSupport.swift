import Foundation

// MARK: - Cancellable Debouncer (Coalesces WS bursts into one domain refresh)

@MainActor
final class IOSDebouncer {
    private var task: Task<Void, Never>?

    func schedule(after milliseconds: Int = 900, work: @escaping @MainActor () async -> Void) {
        task?.cancel()
        task = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(milliseconds))
            guard !Task.isCancelled else { return }
            await work()
        }
    }

    func cancel() {
        task?.cancel()
        task = nil
    }
}

// MARK: - Action Error Formatting (Surfaces FastAPI detail verbatim + 423 firewall explanation)

enum IOSActionErrorText {
    static func format(_ error: Error) -> String {
        let base = APIError.message(for: error)
        if APIError.httpStatusCode(for: error) == 423 {
            let hint = L10n.zh(
                "风控防火墙正在服务端拦截券商订单：可先在「风控」临时解除禁止新开仓后再平仓，或前往交易所 App 平仓（内部模拟盘平仓不受此限制）。",
                en: "Risk firewall is blocking broker orders server-side. Temporarily lift manual block in Shield to close, or close in your exchange app (internal paper close is unaffected)."
            )
            return "\(base)\n\(hint)"
        }
        if APIError.httpStatusCode(for: error) == 403 {
            let hint = L10n.zh(
                "当前账户为只读权限（viewer）或缺少该操作权限，请联系管理员提升角色权限。",
                en: "Current role lacks permission for this action (viewer/read-only). Contact an admin to elevate permissions."
            )
            return "\(base)\n\(hint)"
        }
        return base
    }
}

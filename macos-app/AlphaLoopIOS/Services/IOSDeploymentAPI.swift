import Foundation

struct IOSDeploymentAPI {
    let client: any NetworkClientProtocol

    static let allowedActions: Set<String> = ["pause", "resume", "stop", "run-now"]

    func getDeployments() async throws -> [IOSDeploymentItem] {
        let env: IOSDeploymentsEnvelope = try await client.get("/api/v2/execution/deployments")
        return env.deployments
    }

    @discardableResult
    func controlDeployment(id: Int, action: String) async throws -> IOSDeploymentControlResponse {
        guard Self.allowedActions.contains(action) else {
            throw APIError.httpError(statusCode: 422, message: "Unsupported deployment action: \(action)")
        }
        let path = "/api/v2/execution/deployments/\(id)/\(action)"
        return try await client.post(path, body: nil)
    }

    func getStrategyRuns(limit: Int = 20) async throws -> [IOSStrategyRunItem] {
        let endpoint = IOSAPIQuery.endpoint(
            "/api/v2/strategy-runs",
            items: [URLQueryItem(name: "limit", value: String(min(200, max(1, limit))))]
        )
        let box: IOSListEnvelope<IOSStrategyRunItem> = try await client.get(endpoint)
        return box.items
    }

    func getStrategyRunLedger(runId: String, limit: Int = 20) async throws -> [IOSStrategyRunLedgerEvent] {
        let base = "/api/v2/strategy-runs/\(IOSAPIQuery.pathSegment(runId))/ledger"
        let endpoint = IOSAPIQuery.endpoint(
            base,
            items: [URLQueryItem(name: "limit", value: String(min(200, max(1, limit))))]
        )
        let box: IOSListEnvelope<IOSStrategyRunLedgerEvent> = try await client.get(endpoint)
        return box.items
    }
}

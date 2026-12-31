import SwiftUI

extension PulseViewModel {
    convenience init(env: IOSAppEnvironment) {
        self.init(client: env.client, accountMode: env.accountMode)
        loadCachedSnapshot = { [weak env] mode in
            env?.loadPulseSnapshot(for: mode)
        }
        saveCachedSnapshot = { [weak env] snapshot in
            env?.savePulseSnapshot(snapshot)
        }
    }
}

extension StrategyBotsViewModel {
    convenience init(env: IOSAppEnvironment) {
        self.init(client: env.client, accountMode: env.accountMode)
    }
}

extension OpportunitiesViewModel {
    convenience init(env: IOSAppEnvironment) {
        self.init(client: env.client, accountMode: env.accountMode)
    }
}

extension ShieldViewModel {
    convenience init(env: IOSAppEnvironment) {
        self.init(client: env.client, accountMode: env.accountMode)
    }
}

extension SymbolDetailViewModel {
    convenience init(env: IOSAppEnvironment, inspection: IOSSymbolInspection) {
        self.init(client: env.client, accountMode: env.accountMode, inspection: inspection)
    }
}

extension SignalDetailViewModel {
    convenience init(env: IOSAppEnvironment, signalId: String, initialSignal: IOSSignalItem? = nil) {
        self.init(client: env.client, accountMode: env.accountMode, signalId: signalId, initialSignal: initialSignal)
    }
}

extension PositionDetailViewModel {
    convenience init(env: IOSAppEnvironment, target: IOSPositionTarget) {
        self.init(client: env.client, accountMode: env.accountMode, target: target)
    }
}

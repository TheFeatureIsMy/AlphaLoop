import SwiftUI

@main
struct AlphaLoopIOSApp: App {
    @UIApplicationDelegateAdaptor(IOSQuickActionsDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup {
            IOSRootView()
        }
    }
}

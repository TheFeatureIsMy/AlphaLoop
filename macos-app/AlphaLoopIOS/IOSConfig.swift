import Foundation

enum IOSConfig {
    static let productionURLString = "https://api.novspaceai.xyz"
    static let localDevURLString = "http://127.0.0.1:8000"
    static let webAppURLString = "https://app.novspaceai.xyz"

    /// Resolves API base URL in order:
    /// 1. User runtime override in UserDefaults
    /// 2. Info.plist `APIBaseURL` (Debug: 127.0.0.1:8000, Release: api.novspaceai.xyz)
    /// 3. Compile-time fallback
    static var apiBaseURL: URL {
        if let override = UserDefaults.standard.string(forKey: "apiBaseURL")?
            .trimmingCharacters(in: .whitespacesAndNewlines),
           let url = URL(string: override), !override.isEmpty, url.scheme != nil {
            return url
        }
        if let raw = Bundle.main.object(forInfoDictionaryKey: "APIBaseURL") as? String {
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty, !trimmed.contains("$("), let url = URL(string: trimmed), url.scheme != nil {
                return url
            }
        }
        #if targetEnvironment(simulator)
        return URL(string: localDevURLString)!
        #else
        return URL(string: productionURLString)!
        #endif
    }
}

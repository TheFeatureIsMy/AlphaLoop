// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "CandleKit",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "CandleKit", targets: ["CandleKit"]),
        .library(name: "CandleKitCore", targets: ["CandleKitCore"]),
    ],
    targets: [
        .target(name: "CandleKitCore"),
        .target(name: "CandleKit", dependencies: ["CandleKitCore"]),
    ]
)

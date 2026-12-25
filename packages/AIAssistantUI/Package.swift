// swift-tools-version:5.9

import PackageDescription
import Foundation

#if os(macOS)
let portableOnly = Context.environment["LOOM_PORTABLE"] == "1"
#else
let portableOnly = true
#endif
let engine = Context.environment["TELEGRAM_ENGINE"] ?? ""

let sharedTargets: [Target] = [
    .target(name: "AssistantMotion", dependencies: [.product(name: "PlatformServices", package: "PlatformServices")]),
    .testTarget(name: "AssistantMotionTests", dependencies: ["AssistantMotion", .product(name: "PlatformServices", package: "PlatformServices")]),
    .target(name: "AssistantRules"),
    .testTarget(name: "AssistantRulesTests", dependencies: ["AssistantRules"]),
    .executableTarget(name: "WidgetHTMLCompiler"),
    .plugin(name: "WidgetHTMLPlugin", capability: .buildTool(), dependencies: ["WidgetHTMLCompiler"]),
]

#if os(Windows)
let duckMemory: [Target] = []
let duckTests = ["AIDuckRemoteTestCase.swift", "AIDuckRemoteTests.swift"]
#else
let duckMemory: [Target] = portableOnly ? [.target(name: "DuckMemory", path: "Tests/DuckMemory")] : []
let duckTests: [String] = []
#endif

let package: Package
if portableOnly && engine.isEmpty {
package = Package(
    name: "AIAssistantUI",
    dependencies: [.package(path: "../Loom"), .package(path: "../PlatformServices")],
    targets: sharedTargets + duckMemory + [
        .target(name: "AIAssistantUI", dependencies: ["AssistantMotion", .product(name: "LoomCore", package: "Loom"), .product(name: "LoomWireBytes", package: "Loom"), "PlatformServices"],
                path: "Sources/AIAssistantUI/DuckWire"),
        .testTarget(name: "AIAssistantUITests", dependencies: ["AIAssistantUI", "PlatformServices"] + duckMemory.map { .target(name: $0.name) },
                    path: "Tests/AIAssistantUITests/DuckWire", exclude: duckTests),
    ]
)
} else {
let macOnlyTests = [
    "AIAssistantArtworkTests.swift", "AIDuckRemoteImageTests.swift", "AIFloatingBubbleHostTests.swift",
    "AIFloatingContextDropTests.swift", "AIFloatingPanelHostTests.swift", "AIFloatingSwapRevealTests.swift",
]
let deps: [(String, String)] = [
    ("DocumentXPC", "../DocumentXPC"),
    ("MediaDecodeXPC", "../MediaDecodeXPC"),
    ("SharedCore", "../SharedCore"),
    ("TelegramContext", "../TelegramContext"),
    ("TelegramUtils", "../TelegramUtils"),
    ("TelegramTheme", "../TelegramTheme"),
    ("InputDataUI", "../InputDataUI"),
    ("ChatModeTypes", "../ChatModeTypes"),
    ("LocalAgent", "../../tools/agent-harness/Packages/LocalAgent"),
    ("LockdownMode", "../LockdownMode"),
    ("InlineStickerLayer", "../InlineStickerLayer"),
    ("LoomWidgets", "../LoomWidgets"),
    ("NeuralActivityViews", "../NeuralActivityViews"),
]

package = Package(
    name: "AIAssistantUI",
    platforms: [.macOS(.v10_13)],
    products: [
        .library(name: "AIAssistantUI", targets: ["AIAssistantUI"]),
    ],
    dependencies: [
        .package(name: "BoundedInflate", path: "../BoundedInflate"),
        .package(name: "Loom", path: "../Loom"),
        .package(name: "LoomTelegram", path: "../LoomTelegram"), .package(name: "PlatformServices", path: "../PlatformServices"),
        .package(name: "InputView", path: "../InputView"),
    ] + deps.map { .package(name: $0.0, path: $0.1) },
    targets: sharedTargets + duckMemory + [
        .target(
            name: "AIAssistantUI",
            dependencies: [
                "AssistantMotion", "AssistantRules",
                .product(name: "LoomAssetClient", package: "Loom"),
                .product(name: "LoomCore", package: "Loom"),
                .product(name: "LoomTelegram", package: "LoomTelegram"),
                .product(name: "LoomUI", package: "Loom"),
                .product(name: "LoomWireBytes", package: "Loom"), .product(name: "InputView", package: "InputView"), .product(name: "ZipArchive", package: "BoundedInflate"),
            ] + deps.map { .product(name: $0.0, package: $0.0, condition: nil) },
            path: "Sources/AIAssistantUI",
            exclude: ["Loom", "WidgetHTML"], resources: [.copy("Resources/DictatorLogo.png"), .copy("Resources/DictatorMark.png")], plugins: [
                .plugin(name: "LoomScreensPlugin", package: "LoomTelegram"),
                .plugin(name: "WidgetHTMLPlugin"),
            ]),
        .testTarget(
            name: "AIAssistantUITests",
            dependencies: [
                "AIAssistantUI",
                .product(name: "ContentDigest", package: "BoundedInflate"),
                .product(name: "LocalAgent", package: "LocalAgent"),
                .product(name: "SharedCore", package: "SharedCore"),
                .product(name: "InputDataUI", package: "InputDataUI"),
                .product(name: "LoomCore", package: "Loom"),
                .product(name: "LoomUI", package: "Loom"),
                .product(name: "MediaDecodeXPC", package: "MediaDecodeXPC"),
                .product(name: "TelegramTheme", package: "TelegramTheme"),
            ] + duckMemory.map { .target(name: $0.name) },
            path: "Tests/AIAssistantUITests",
            exclude: portableOnly ? macOnlyTests + duckTests.map { "DuckWire/" + $0 } : [])
    ]
)
}

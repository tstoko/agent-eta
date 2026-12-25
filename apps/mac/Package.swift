// swift-tools-version: 6.0
// Two independent halves: the helper that Claude Code's hooks call, and the floating pill.
// See docs/superpowers/specs/2026-12-25-mac-pill-design.md.
import PackageDescription

let package = Package(
    name: "AgentETA",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "eta-claude-hook", targets: ["eta-claude-hook"]),
        .executable(name: "EtaPill", targets: ["EtaPill"]),
    ],
    targets: [
        .target(name: "EtaHookCore"),
        .executableTarget(name: "eta-claude-hook", dependencies: ["EtaHookCore"]),
        .target(name: "EtaPillCore"),
        .executableTarget(name: "EtaPill", dependencies: ["EtaPillCore"]),
        .testTarget(name: "EtaHookCoreTests", dependencies: ["EtaHookCore"]),
        .testTarget(
            name: "EtaPillCoreTests", dependencies: ["EtaPillCore"], resources: [.copy("Fixtures")]),
    ]
)

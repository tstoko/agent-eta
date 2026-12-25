import Foundation

/// The built eta-claude-hook, run as Claude Code runs it: a process with JSON on stdin.
/// Every run gets its own support folder and address; nothing of the computer's is used.
struct Helper {
    private final class Anchor {}

    static let executable = Bundle(for: Anchor.self).bundleURL.deletingLastPathComponent()
        .appending(path: "eta-claude-hook")

    /// The first start of a freshly built program takes long, while macOS checks it.
    private static let warm: Void = {
        let process = Process()
        process.executableURL = executable
        process.environment = ["ETA_SUPPORT_DIR": "/dev/null", "ETA_URL": "http://127.0.0.1:1"]
        process.standardInput = FileHandle.nullDevice
        try? process.run()
        process.waitUntilExit()
    }()

    var support: URL
    /// Nothing listens there.
    var server = "http://127.0.0.1:1"

    struct Result {
        var status: Int32
        var output: String
        var seconds: Double
    }

    func start(_ input: Data) throws -> (Process, Pipe) {
        let process = Process()
        process.executableURL = Self.executable
        process.environment = ["ETA_SUPPORT_DIR": support.path, "ETA_URL": server]
        let stdin = Pipe()
        let output = Pipe()
        process.standardInput = stdin
        process.standardOutput = output
        process.standardError = output
        try process.run()
        // A helper that stops reading early must not break the test.
        signal(SIGPIPE, SIG_IGN)
        try? stdin.fileHandleForWriting.write(contentsOf: input)
        try? stdin.fileHandleForWriting.close()
        return (process, output)
    }

    func run(_ input: Data) throws -> Result {
        _ = Self.warm
        let began = ContinuousClock.now
        let (process, pipe) = try start(input)
        let output = (try? pipe.fileHandleForReading.readToEnd()) ?? Data()
        process.waitUntilExit()
        let took = ContinuousClock.now - began
        return Result(
            status: process.terminationStatus, output: String(decoding: output, as: UTF8.self),
            seconds: Double(took.components.seconds) + Double(took.components.attoseconds) / 1e18)
    }
}

func temporaryFolder() throws -> URL {
    let folder = URL.temporaryDirectory.appending(path: "eta-hook-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    return folder
}

/// The waiting events, oldest first.
func spooled(_ support: URL) throws -> [[String: Any]] {
    let spool = support.appending(path: "spool")
    let names = ((try? FileManager.default.contentsOfDirectory(atPath: spool.path)) ?? [])
        .filter { $0.hasSuffix(".json") }.sorted()
    return try names.map { name in
        let file = try JSONSerialization.jsonObject(with: Data(contentsOf: spool.appending(path: name)))
        return (file as! [String: Any])["event"] as! [String: Any]
    }
}

func mode(_ url: URL) throws -> Int {
    try FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as! Int
}

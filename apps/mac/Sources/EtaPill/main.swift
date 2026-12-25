// The floating pill. `EtaPill` follows the server; `EtaPill --demo STATE [--open]` shows a made-up
// state without one; `EtaPill --pictures FOLDER` draws every state into image files and ends.
import AppKit
import EtaPillCore

/// Only http(s); anything else in ETA_URL is a mistake that must not become a request.
func serverAddress() -> URL {
    let given = ProcessInfo.processInfo.environment["ETA_URL"].flatMap(URL.init(string:))
    if let given, ["http", "https"].contains(given.scheme), given.host() != nil { return given }
    return URL(string: "http://127.0.0.1:8791")!
}

func value(after option: String) -> String? {
    let arguments = CommandLine.arguments
    guard let at = arguments.firstIndex(of: option), at + 1 < arguments.count else { return nil }
    return arguments[at + 1]
}

func usage() -> Never {
    let states = DemoState.allCases.map(\.rawValue).joined(separator: "|")
    FileHandle.standardError.write(
        Data("usage: EtaPill [--demo \(states) [--open] | --pictures FOLDER]\n".utf8))
    exit(64)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

if CommandLine.arguments.contains("--pictures") {
    guard let folder = value(after: "--pictures") else { usage() }
    do { try drawPictures(into: URL(fileURLWithPath: folder)) } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        exit(1)
    }
    exit(0)
}

var demo: DemoState?
if CommandLine.arguments.contains("--demo") {
    guard let state = value(after: "--demo").flatMap(DemoState.init(rawValue:)) else { usage() }
    demo = state
} else if let id = Bundle.main.bundleIdentifier,
    NSRunningApplication.runningApplications(withBundleIdentifier: id).contains(where: { $0 != .current })
{
    exit(0)  // one pill is enough
}

let controller = PillController(server: serverAddress(), demo: demo)
controller.start(open: CommandLine.arguments.contains("--open"))
app.run()

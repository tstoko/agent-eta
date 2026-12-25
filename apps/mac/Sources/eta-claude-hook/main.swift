// The command Claude Code's hooks call, with the hook's input on stdin.
// See docs/superpowers/specs/2026-12-25-mac-pill-design.md.
import EtaHookCore
import Foundation

let now = Date()
let environment = ProcessInfo.processInfo.environment
let support =
    environment["ETA_SUPPORT_DIR"].flatMap { $0.isEmpty ? nil : URL(filePath: $0) }
    ?? URL.homeDirectory.appending(path: "Library/Application Support/Agent ETA")

if let data = try? FileHandle.standardInput.readToEnd(),
    let input = try? JSONDecoder().decode(HookInput.self, from: data)
{
    try? Store(root: support).update(session: input.sessionID) { state in
        map(input, state: state, at: now) { UUID().uuidString.lowercased() }
    }
}
exit(0)

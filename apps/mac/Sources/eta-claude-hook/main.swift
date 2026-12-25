// The command Claude Code's hooks call, with the hook's input on stdin.
// See docs/superpowers/specs/2026-12-25-mac-pill-design.md.
//
// It must never disturb Claude Code: what a hook prints can become context for Claude, and exit
// code 2 blocks. So it prints nothing, always exits 0, and is gone within a second, whatever the
// server does. Only on a very busy computer may saving a report take longer, at most 3 seconds:
// a lost one would leave a finished request on the screen.
import EtaHookCore
import Foundation

private let largestInput = 8_000_000

let began = ContinuousClock.now
let now = Date()

let nowhere = open("/dev/null", O_WRONLY)
dup2(nowhere, STDOUT_FILENO)
dup2(nowhere, STDERR_FILENO)
signal(SIGPIPE, SIG_IGN)
// Whatever hangs, this ends it. What is written is written whole or not at all.
signal(SIGALRM) { _ in _exit(0) }

/// Ends the process after this time, instead of after what was said before.
func end(after limit: Duration) {
    let (seconds, rest) = limit.components
    var alarm = itimerval(
        it_interval: timeval(), it_value: timeval(tv_sec: Int(seconds), tv_usec: Int32(rest / 1_000_000_000_000)))
    setitimer(ITIMER_REAL, &alarm, nil)
}

end(after: .milliseconds(900))

/// Nil if it is too large; it is read to the end all the same, so that nothing breaks upstream.
func readInput() -> Data? {
    var data = Data()
    var size = 0
    while let chunk = try? FileHandle.standardInput.read(upToCount: 1 << 16), !chunk.isEmpty {
        size += chunk.count
        if size <= largestInput {
            data.append(chunk)
        }
    }
    return size <= largestInput ? data : nil
}

let environment = ProcessInfo.processInfo.environment
let support =
    environment["ETA_SUPPORT_DIR"].flatMap { $0.isEmpty ? nil : URL(filePath: $0) }
    ?? URL.homeDirectory.appending(path: "Library/Application Support/Agent ETA")

if let data = readInput(), let input = try? JSONDecoder().decode(HookInput.self, from: data) {
    end(after: .seconds(3))
    try? Store(root: support).update(session: input.sessionID) { state in
        map(input, state: state, at: now) { UUID().uuidString.lowercased() }
    }
}
// What cannot be sent now goes with the next report.
let left = max(.milliseconds(850) - (ContinuousClock.now - began), .milliseconds(200))
end(after: left + .milliseconds(50))
if let server = serverURL(environment["ETA_URL"]) {
    flush(spool: support.appending(path: "spool"), to: server, budget: left)
}
exit(0)

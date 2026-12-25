import Foundation
import Testing

@testable import EtaHookCore

/// tests/release/test_mac_hook_events.py gives these events to the server's schema and reducer.
/// After a change of the events: ETA_WRITE_FIXTURES=1 swift test ...
@Test func theEventsMatchTheFixtureOfThePythonContractTest() throws {
    var session = Session()
    var events: [WireEvent] = []
    func send(_ event: String, at seconds: Double, _ extra: [String: Any] = [:]) {
        events += session.send(event, at: seconds, extra)
    }
    send("SessionStart", at: 0, ["source": "startup", "model": "claude-a"])
    // Waits for a permission from 10 to 32 s.
    send("UserPromptSubmit", at: 0, ["prompt": "Please fix the typo.\n"])
    send("PermissionRequest", at: 10, ["tool_name": "Bash"])
    send("PostToolUse", at: 40, ["duration_ms": 8000])
    send("PostToolUse", at: 100)
    send("Stop", at: 130)
    // Fails, is cancelled, is cancelled without a report.
    send("UserPromptSubmit", at: 200)
    send("StopFailure", at: 230, ["error": "rate_limit"])
    send("UserPromptSubmit", at: 300)
    send("Interrupt", at: 320, ["source": "user"])
    send("UserPromptSubmit", at: 400)
    // Stops while still marked as waiting: how long it worked is unknown.
    send("UserPromptSubmit", at: 450)
    send("PermissionRequest", at: 460)
    send("Stop", at: 470)
    // The session ends in the middle of a request.
    send("UserPromptSubmit", at: 500)
    send("SessionEnd", at: 520)

    var repository = URL(filePath: #filePath)
    for _ in 0..<5 {
        repository.deleteLastPathComponent()
    }
    let fixture = repository.appending(path: "tests/fixtures/mac/hook_events.json")
    let written = encoded(events) + "\n"
    if ProcessInfo.processInfo.environment["ETA_WRITE_FIXTURES"] != nil {
        try FileManager.default.createDirectory(
            at: fixture.deletingLastPathComponent(), withIntermediateDirectories: true)
        try written.write(to: fixture, atomically: true, encoding: .utf8)
    }
    #expect((try? String(contentsOf: fixture, encoding: .utf8)) == written)
}

import Foundation
import Testing

@testable import EtaHookCore

private func input(_ event: String, session: String = "s-1", _ extra: [String: Any] = [:]) -> Data {
    var fields: [String: Any] = ["session_id": session, "cwd": projectFolder, "hook_event_name": event]
    fields.merge(extra) { _, new in new }
    return hookData(fields)
}

private func apply(_ store: Store, _ event: String, session: String = "s-1", at seconds: Double = 0) throws {
    try store.update(session: session) { state in
        map(hook(event, ["session_id": session]), state: state, at: epoch + seconds) { UUID().uuidString }
    }
}

private func runAtOnce(_ count: Int, _ helper: Helper, _ data: Data) throws {
    let started = try (0..<count).map { _ in try helper.start(data) }
    for (process, _) in started {
        process.waitUntilExit()
        #expect(process.terminationStatus == 0)
    }
}

/// Real processes, as Claude Code starts them: the lock is between processes, not threads.
@Test func test_forty_processes_at_once_make_one_task() throws {
    let support = try temporaryFolder()
    let helper = Helper(support: support)

    // Forty prompts: a lost update would repeat a task id or report the run twice.
    try runAtOnce(40, helper, input("UserPromptSubmit"))
    var events = try spooled(support)
    #expect(events.filter { $0["event_type"] as? String == "run_started" }.count == 1)
    let started = events.filter { $0["event_type"] as? String == "task_started" }
    #expect(Set(started.map { $0["task_id"] as! String }) == Set((1...40).map { "cc.s-1.1.\($0)" }))

    // Forty reports of the same request: it waits once and ends once, and is not opened again.
    try runAtOnce(40, helper, input("PermissionRequest"))
    try runAtOnce(20, helper, input("Stop"))
    try runAtOnce(20, helper, input("PostToolUse"))
    events = try spooled(support)
    let last = events.filter { $0["task_id"] as? String == "cc.s-1.1.40" }.map { $0["event_type"] as! String }
    #expect(last.filter { $0 != "run_started" } == ["task_started", "task_blocked", "task_completed"])
}

/// On a busy computer another hook can hold the lock for long. The report is worth more than the wait.
@Test func aReportIsSavedEvenIfItHasToWaitForItsTurn() throws {
    let support = try temporaryFolder()
    let helper = Helper(support: support)
    try Files.makeFolder(support.appending(path: "state"))
    var lock = Files.Lock(support.appending(path: "state/s-1.lock"))
    #expect(lock != nil)
    let (process, _) = try helper.start(input("UserPromptSubmit"))
    Thread.sleep(forTimeInterval: 1.3)
    lock = nil
    process.waitUntilExit()
    #expect(process.terminationStatus == 0)
    #expect(try spooled(support).count == 2)
}

@Test func theStateIsCarriedFromOneCallToTheNext() throws {
    let support = try temporaryFolder()
    let store = Store(root: support)
    try apply(store, "UserPromptSubmit")
    try apply(store, "Stop", at: 5)
    let events = try spooled(support)
    #expect(events.map { $0["event_type"] as! String } == ["run_started", "task_started", "task_completed"])
}

@Test func theFolderNameGoesWithTheStartOfARun() throws {
    let support = try temporaryFolder()
    try apply(Store(root: support), "UserPromptSubmit")
    let spool = support.appending(path: "spool")
    let names = try FileManager.default.contentsOfDirectory(atPath: spool.path).filter { $0.hasSuffix(".json") }
    let files = try names.sorted().map { try String(contentsOf: spool.appending(path: $0), encoding: .utf8) }
    #expect(files.map { $0.contains("\"workflow_name\":\"My Project\"") } == [true, false])
    #expect(files.allSatisfy { !$0.contains("Users") })
}

@Test func test_corrupt_state_file_starts_afresh() throws {
    let support = try temporaryFolder()
    let state = support.appending(path: "state")
    try FileManager.default.createDirectory(at: state, withIntermediateDirectories: true)
    try Data("{ half".utf8).write(to: state.appending(path: "s-1.json"))
    try apply(Store(root: support), "UserPromptSubmit")
    #expect(try spooled(support).map { $0["task_id"] as! String } == ["cc.s-1.1.1", "cc.s-1.1.1"])
    #expect(try Data(contentsOf: state.appending(path: "s-1.json")).first == UInt8(ascii: "{"))
}

@Test(arguments: ["../escape", "a/b", "", "a b", "é", "dot.dot", String(repeating: "a", count: 65)])
func test_strange_session_id_is_ignored(session: String) throws {
    let support = try temporaryFolder().appending(path: "support")
    var called = false
    try Store(root: support).update(session: session) { state in
        called = true
        return (state, [])
    }
    #expect(!called)
    #expect(!FileManager.default.fileExists(atPath: support.path))
}

@Test func test_permissions_are_private() throws {
    let previous = umask(0o022)
    defer { umask(previous) }
    let support = try temporaryFolder().appending(path: "support")
    try apply(Store(root: support), "UserPromptSubmit")
    for folder in ["", "state", "spool"] {
        #expect(try mode(support.appending(path: folder)) == 0o700)
    }
    for folder in ["state", "spool"] {
        let inside = support.appending(path: folder)
        let names = try FileManager.default.contentsOfDirectory(atPath: inside.path)
        #expect(!names.isEmpty)
        for name in names {
            #expect(try mode(inside.appending(path: name)) == 0o600)
        }
    }
}

@Test func statesUnusedForThirtyDaysAreRemoved() throws {
    let support = try temporaryFolder()
    let store = Store(root: support)
    try apply(store, "UserPromptSubmit", session: "old")
    try apply(store, "UserPromptSubmit", session: "recent")
    let state = support.appending(path: "state")
    for (name, days) in [("old.json", 31.0), ("old.lock", 31.0), ("recent.json", 29.0)] {
        try FileManager.default.setAttributes(
            [.modificationDate: Date(timeIntervalSinceNow: -days * 86400)],
            ofItemAtPath: state.appending(path: name).path)
    }
    try apply(store, "UserPromptSubmit", session: "new")
    let left = try FileManager.default.contentsOfDirectory(atPath: state.path).sorted()
    #expect(left == ["new.json", "new.lock", "recent.json", "recent.lock"])
}

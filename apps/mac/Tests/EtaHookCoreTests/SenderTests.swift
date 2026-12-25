import Foundation
import Testing

@testable import EtaHookCore

private let budget = Duration.milliseconds(800)

private func report(_ support: URL, _ event: String = "UserPromptSubmit", session: String = "s-1") throws {
    try Store(root: support).update(session: session) { state in
        map(hook(event, ["session_id": session]), state: state, at: Date()) { UUID().uuidString }
    }
}

private func send(_ support: URL, to server: Server) {
    flush(spool: support.appending(path: "spool"), to: server.url, budget: budget)
}

private func log(_ support: URL) -> String {
    (try? String(contentsOf: support.appending(path: "logs/hook.log"), encoding: .utf8)) ?? ""
}

/// `count` waiting events as the store writes them.
private func fill(_ support: URL, _ count: Int) throws {
    let spool = support.appending(path: "spool")
    try FileManager.default.createDirectory(at: spool, withIntermediateDirectories: true)
    for number in 0..<count {
        let name = String(format: "%017d-00000000.json", number)
        try Data(#"{"event":{"event_id":"e\#(number)"}}"#.utf8).write(to: spool.appending(path: name))
    }
}

@Test func test_server_down_keeps_events_and_later_sends_them() throws {
    let support = try temporaryFolder()
    try report(support)
    flush(spool: support.appending(path: "spool"), to: URL(string: "http://127.0.0.1:1")!, budget: budget)
    #expect(try spooled(support).count == 2)

    try report(support, "Stop")
    let server = try Server { _ in .status(200, #"{"conflicts":0}"#) }
    send(support, to: server)
    let sent = server.eventRequests.flatMap(\.events).map { $0["event_type"] as! String }
    #expect(sent == ["run_started", "task_started", "task_completed"])
    #expect(try spooled(support).isEmpty)
    #expect(log(support).isEmpty)
}

@Test(arguments: [500, 503, 401, 403, 404, 429])
func anAnswerThatIsNotAboutTheEventsKeepsThem(code: Int) throws {
    let support = try temporaryFolder()
    try report(support)
    let server = try Server { _ in .status(code) }
    send(support, to: server)
    #expect(try spooled(support).count == 2)
}

@Test func test_hanging_server_costs_less_than_one_second() throws {
    let support = try temporaryFolder()
    let server = try Server { _ in .silence }
    let helper = Helper(support: support, server: server.url.absoluteString)
    let data = hookData(["session_id": "s-1", "cwd": projectFolder, "hook_event_name": "UserPromptSubmit"])
    let result = try helper.run(data)
    #expect(result.seconds < 1, "took \(result.seconds) s")
    #expect(result.status == 0 && result.output.isEmpty)
    #expect(try spooled(support).count == 2)
    #expect(!server.requests.isEmpty)
}

@Test func test_poisoned_event_does_not_block_the_rest() throws {
    let support = try temporaryFolder()
    try report(support, session: "good-1")
    try report(support, session: "poison")
    try report(support, session: "good-2")
    let server = try Server { request in
        let invalid = request.events.enumerated()
            .filter { ($0.element["run_id"] as! String).contains("poison") }
            .map { #"{"index":\#($0.offset),"errors":[]}"# }
        if invalid.isEmpty { return .status(200) }
        return .status(422, #"{"detail":{"message":"invalid","invalid":[\#(invalid.joined(separator: ","))]}}"#)
    }
    send(support, to: server)
    #expect(try spooled(support).isEmpty)
    #expect(server.eventRequests.map(\.events.count) == [6, 4])
    #expect(log(support).contains("refused 422"))
    #expect(!log(support).contains("poison"))
}

/// A refusal without a list of events (409, or a 422 about the request): one at a time.
@Test(arguments: [
    (409, #"{"detail":{"message":"task_id already belongs","details":["poison"]}}"#),
    (422, #"{"detail":[{"msg":"poison"}]}"#),
    (413, "poison"),
])
func aRefusedBatchIsSentOneByOne(code: Int, body: String) throws {
    let support = try temporaryFolder()
    try report(support, session: "good-1")
    try report(support, session: "poison")
    let server = try Server { request in
        request.events.contains { ($0["run_id"] as! String).contains("poison") } ? .status(code, body) : .status(200)
    }
    send(support, to: server)
    #expect(try spooled(support).isEmpty)
    #expect(server.eventRequests.map(\.events.count) == [4, 1, 1, 1, 1])
    #expect(log(support).contains("refused \(code)"))
    #expect(!log(support).contains("poison"))
}

@Test func conflictsAreNotSentAgainAndAreLogged() throws {
    let support = try temporaryFolder()
    try report(support)
    let server = try Server { _ in .status(200, #"{"accepted":1,"conflicts":1}"#) }
    send(support, to: server)
    #expect(try spooled(support).isEmpty)
    #expect(log(support).contains("refused conflict"))
}

@Test func theOldestAreSentFirstAndAtMostFiveHundredAtATime() throws {
    let support = try temporaryFolder()
    try fill(support, 1200)
    let server = try Server { _ in .status(200) }
    send(support, to: server)
    #expect(server.eventRequests.map(\.events.count) == [500, 500, 200])
    #expect(server.eventRequests[1].events.first?["event_id"] as? String == "e500")
}

@Test func theOldestAreDroppedBeyondFiveThousand() throws {
    let support = try temporaryFolder()
    try fill(support, 5003)
    flush(spool: support.appending(path: "spool"), to: URL(string: "http://127.0.0.1:1")!, budget: budget)
    let left = try spooled(support)
    #expect(left.count == 5000)
    #expect(left.first?["event_id"] as? String == "e3")
    #expect(log(support).contains("dropped 3"))
}

@Test func anUnreadableFileIsRemoved() throws {
    let support = try temporaryFolder()
    try fill(support, 1)
    try Data("{".utf8).write(to: support.appending(path: "spool/00000000000000009-00000000.json"))
    let server = try Server { _ in .status(200) }
    send(support, to: server)
    #expect(try spooled(support).isEmpty)
    #expect(log(support).contains("unreadable"))
}

@Test(arguments: [201, 409])
func theWorkflowIsNamedBeforeTheEventsOfANewRun(code: Int) throws {
    let support = try temporaryFolder()
    try report(support, session: "a")
    try report(support, session: "b")
    let server = try Server { $0.path == "/v1/workflows" ? .status(code) : .status(200) }
    send(support, to: server)
    #expect(server.requests.map(\.path) == ["/v1/workflows", "/v1/events"])
    let workflow = try JSONSerialization.jsonObject(with: server.requests[0].body) as! [String: String]
    #expect(workflow == ["workflow_id": projectID, "name": "My Project"])
    #expect(try spooled(support).isEmpty)
    #expect(log(support).isEmpty)
}

@Test func onlyOneProcessSendsAtATime() throws {
    let support = try temporaryFolder()
    try report(support)
    let server = try Server { _ in .status(200) }
    let held = Files.Lock(support.appending(path: "spool/.send.lock"))
    #expect(held != nil)
    send(support, to: server)
    #expect(server.requests.isEmpty)
    #expect(try spooled(support).count == 2)
}

/// The other hook could not take the lock, so the sender has to take its event along.
@Test func whatArrivesWhileSendingIsSentToo() throws {
    let support = try temporaryFolder()
    try report(support)
    let server = try Server { request in
        if request.events.count == 2 { try! report(support, "Stop") }
        return .status(200)
    }
    send(support, to: server)
    #expect(server.eventRequests.map(\.events.count) == [2, 1])
    #expect(try spooled(support).isEmpty)
}

@Test func aRedirectIsNotFollowed() throws {
    let support = try temporaryFolder()
    try report(support)
    let elsewhere = try Server { _ in .status(200) }
    let server = try Server { [to = elsewhere.url] _ in .redirect("\(to.absoluteString)/v1/events") }
    send(support, to: server)
    #expect(elsewhere.requests.isEmpty)
    #expect(try spooled(support).count == 2)
}

@Test(arguments: [
    (nil, "http://127.0.0.1:8791"), ("", "http://127.0.0.1:8791"),
    ("http://127.0.0.1:9000", "http://127.0.0.1:9000"), ("http://localhost:9000", "http://localhost:9000"),
    ("http://[::1]:9000", "http://[::1]:9000"), ("http://example.com", "http://127.0.0.1:8791"),
    ("http://127.0.0.1.example.com", "http://127.0.0.1:8791"), ("file:///tmp/x", "http://127.0.0.1:8791"),
])
func nothingIsSentOffThisComputer(value: String?, expected: String) {
    #expect(serverURL(value).absoluteString == expected)
}

@Test func test_never_prints_and_always_exits_zero() throws {
    let valid = hookData(["session_id": "s-1", "cwd": projectFolder, "hook_event_name": "UserPromptSubmit"])
    let huge = hookData(["session_id": "s-2", "hook_event_name": "UserPromptSubmit", "prompt": String(repeating: "x", count: 9_000_000)])
    let inputs = [Data("not json".utf8), Data(), Data("[1]".utf8), Data([0xff, 0xfe, 0]), huge, valid]
    let server = try Server { _ in .status(500, "trouble") }
    for address in ["http://127.0.0.1:1", server.url.absoluteString, "not an address"] {
        let helper = Helper(support: try temporaryFolder(), server: address)
        for input in inputs {
            let result = try helper.run(input)
            #expect(result.status == 0 && result.output.isEmpty && result.seconds < 1)
        }
        // Too large to be read; the next one is taken as usual.
        #expect(try spooled(helper.support).map { $0["run_id"] as! String } == ["cc.s-1.1", "cc.s-1.1"])
    }

    let locked = try temporaryFolder()
    try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: locked.path)
    defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: locked.path) }
    for support in [locked, locked.appending(path: "below"), URL(filePath: "/dev/null")] {
        let result = try Helper(support: support).run(valid)
        #expect(result.status == 0 && result.output.isEmpty)
    }
}

/// Claude Code closes the input; if something does not, the helper still ends.
@Test func anInputThatNeverEndsDoesNotHang() throws {
    let process = Process()
    process.executableURL = Helper.executable
    process.environment = ["ETA_SUPPORT_DIR": try temporaryFolder().path, "ETA_URL": "http://127.0.0.1:1"]
    let stdin = Pipe()
    process.standardInput = stdin
    let began = Date()
    try process.run()
    process.waitUntilExit()
    #expect(process.terminationStatus == 0)
    // 0.9 s, and time for a busy computer to start and end the process.
    #expect(Date().timeIntervalSince(began) < 4)
    withExtendedLifetime(stdin) {}
}

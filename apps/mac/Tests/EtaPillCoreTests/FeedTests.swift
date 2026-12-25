import Foundation
import Testing

@testable import EtaPillCore

/// Everything a feed said so far.
final class Heard: @unchecked Sendable {
    private let lock = NSLock()
    private var snapshots: [Snapshot] = []
    private var task: Task<Void, Never>?
    let feed: Feed

    init(_ server: ScriptedServer, _ change: (inout Timing) -> Void = { _ in }) async {
        var timing = Timing()
        timing.combine = 0.1
        timing.firstRetry = 0.1
        timing.longestRetry = 0.4
        timing.starting = 0
        timing.steady = 0
        change(&timing)
        feed = Feed(server: server.url, timing: timing)
        let boards = await feed.boards()
        task = Task { [weak self] in
            for await snapshot in boards { self?.add(snapshot) }
        }
    }

    deinit { task?.cancel() }

    private func add(_ snapshot: Snapshot) { lock.withLock { snapshots.append(snapshot) } }

    var all: [Snapshot] { lock.withLock { snapshots } }
    var last: Snapshot? { all.last }
    var ended: [Ended] { all.flatMap(\.ended) }

    /// Waits until the last snapshot is so.
    func until(
        _ what: Comment, seconds: Double = 8, at location: SourceLocation = #_sourceLocation,
        _ condition: (Snapshot) -> Bool
    ) async {
        await eventually(what, seconds: seconds, at: location) { last.map(condition) ?? false }
    }
}

func eventually(
    _ what: Comment, seconds: Double = 8, at location: SourceLocation = #_sourceLocation,
    _ condition: () -> Bool
) async {
    let limit = Date(timeIntervalSinceNow: seconds)
    while !condition() {
        if Date() > limit {
            Issue.record("never: \(what)", sourceLocation: location)
            return
        }
        try? await Task.sleep(for: .milliseconds(10))
    }
}

func pause(_ seconds: Double) async { try? await Task.sleep(for: .seconds(seconds)) }

@Suite struct FeedTests {
    let server: ScriptedServer

    init() async throws { server = try await ScriptedServer(["a": .init(run: "one")]) }

    @Test func showsWhatRunsOnceConnected() async {
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.rows.count == 1 }
        #expect(heard.last?.connection == .connected)
        #expect(heard.last?.board?.next?.detail.text(at: Date()) == "2–4 min left")
        #expect(heard.all.first?.connection == .starting)
        #expect(server.requests.contains("GET /v1/tasks?state=open&limit=100"))
        server.stop()
    }

    @Test func aChangeIsShown() async {
        let heard = await Heard(server)
        await heard.until("a board") { $0.board != nil }
        server.set("b", .init(run: "two"))
        await heard.until("both") { $0.board?.count == 2 }
        server.stop()
    }

    @Test func severalOpenTasksOfAWorkflowGetItsForecast() async {
        let heard = await Heard(server)
        server.set("b", .init(run: "two/x", workflow: "w"), tell: false)
        server.set("c", .init(run: "two/x", workflow: "w"))
        await heard.until("both") { $0.board?.count == 2 }
        let path = "GET /v1/workflows/w/forecast?run_id=two%2Fx&quantiles=0.2,0.5,0.8&max_age_seconds=55"
        #expect(server.requests.contains(path))
        #expect(heard.last?.board?.rows.last?.detail.text(at: Date()) == "6–10 min left")
        server.stop()
    }

    @Test func aStreamThatFallsSilentIsReplaced() async {
        let heard = await Heard(server) { $0.silence = 1 }
        await heard.until("a board") { $0.board != nil }
        server.set("b", .init(run: "two"), tell: false)
        await heard.until("the change nobody told") { $0.board?.count == 2 }
        #expect(server.count("GET /v1/stream") >= 2)
        // The server was there all the time, so nothing was said about losing it.
        #expect(!heard.all.contains { $0.connection == .unreachable })
        server.stop()
    }

    @Test func heartbeatsKeepAStream() async {
        server.beat(every: 0.3)
        let heard = await Heard(server) { $0.silence = 1 }
        await heard.until("a board") { $0.board != nil }
        await pause(2.5)
        #expect(server.count("GET /v1/stream") == 1)
        server.stop()
    }

    @Test func withoutServerNoTimesAreShownAndItComesBack() async throws {
        let heard = await Heard(server)
        await heard.until("a board") { $0.board != nil }
        server.stop()
        await heard.until("unreachable") { $0.connection == .unreachable && $0.board == nil }
        try await server.start()
        await heard.until("a board again") { $0.connection == .connected && $0.board?.count == 1 }
        #expect(heard.ended.isEmpty)
        server.stop()
    }

    @Test func aServerThatHangsIsUnreachableSoon() async {
        let heard = await Heard(server) { $0.grace = 0.2 }
        await heard.until("a board") { $0.board != nil }
        server.mute = true
        server.dropStreams()
        await heard.until("unreachable", seconds: 3) { $0.connection == .unreachable && $0.board == nil }
        server.stop()
    }

    @Test func answersWithErrorsAreNoBoard() async {
        server.failing = 500
        let heard = await Heard(server)
        await heard.until("unreachable") { $0.connection == .unreachable && $0.board == nil }
        #expect(!heard.all.contains { $0.board != nil })
        server.failing = nil
        await heard.until("a board") { $0.board?.count == 1 }
        server.stop()
    }

    @Test func aServerThatIsStillStartingIsNotCalledUnreachable() async {
        server.failing = 503
        let heard = await Heard(server) { $0.starting = 1 }
        await pause(0.6)
        #expect(heard.all.allSatisfy { $0.connection == .starting })
        await heard.until("unreachable") { $0.connection == .unreachable }
        server.stop()
    }

    @Test func aBurstOfChangesIsLoadedAtMostThreeTimes() async {
        let heard = await Heard(server) { $0.combine = 0.5 }
        await heard.until("a board") { $0.board != nil }
        let before = server.count("GET /v1/tasks?")
        let began = Date()
        for i in 0..<100 {
            server.set("b\(i % 10)", .init(run: "two"))
            await pause(0.004)
        }
        // About 0.5 s; on a slow computer the changes come over a longer time.
        let most = 2 + Int((Date().timeIntervalSince(began) / 0.5).rounded(.up))
        await heard.until("both") { $0.board?.count == 2 }
        await pause(1)
        #expect((1...most).contains(server.count("GET /v1/tasks?") - before))
        server.stop()
    }

    @Test func idleMakesNoRequests() async {
        server.set("a", nil, tell: false)
        let heard = await Heard(server) { $0.refresh = 0.3 }
        await heard.until("an empty board") { $0.board?.rows.isEmpty == true }
        let before = server.requests.count
        await pause(5)
        #expect(server.requests.count == before)
        server.stop()
    }

    @Test func whatRunsIsRefreshed() async {
        let heard = await Heard(server) { $0.refresh = 0.3 }
        await heard.until("a board") { $0.board != nil }
        let before = server.count("POST /v1/tasks/forecasts")
        await eventually("refreshed") { server.count("POST /v1/tasks/forecasts") >= before + 3 }
        server.stop()
    }

    @Test(arguments: [
        ("completed", nil, Ended.Outcome.completed), ("failed", nil, .failed),
        ("cancelled", nil, .cancelled), ("running", "end_not_observed", .unknown),
    ] as [(String, String?, Ended.Outcome)])
    func endedWithItsOutcome(status: String, reason: String?, outcome: Ended.Outcome) async {
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 1 }
        server.change("a") {
            $0.status = status
            $0.endReason = reason
        }
        await heard.until("gone") { $0.board?.rows.isEmpty == true }
        #expect(heard.ended == [Ended(title: "a", outcome: outcome)])
        #expect(server.count("GET /v1/tasks/a?include_events=false") == 1)
        server.stop()
    }

    @Test func aDeletedTaskHasNotEnded() async {
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 1 }
        server.set("a", nil)
        await heard.until("gone") { $0.board?.rows.isEmpty == true }
        #expect(heard.ended.isEmpty)
        server.stop()
    }

    @Test func onlyAFailedStepOfARunThatGoesOnIsReported() async {
        for step in ["plan", "code", "test"] {
            server.set(step, .init(run: "agents", workflow: "five", key: step), tell: false)
        }
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 2 }
        server.change("plan") { $0.status = "completed" }
        await eventually("looked at") { server.count("GET /v1/tasks/plan?") == 1 }
        server.change("code") { $0.status = "failed" }
        await eventually("the failure") { !heard.ended.isEmpty }
        #expect(heard.ended == [Ended(title: "five: code", outcome: .failed)])
        server.change("test") { $0.status = "completed" }
        await eventually("the end") { heard.ended.count == 2 }
        #expect(heard.ended.last == Ended(title: "five", outcome: .completed))
        server.stop()
    }

    /// Claude Code: one run per session, one task per request, and a queued request starts at once.
    @Test(arguments: [("completed", Ended.Outcome.completed), ("failed", .failed)])
    func aRequestHasEndedEvenIfTheNextOneFollowsAtOnce(status: String, outcome: Ended.Outcome) async {
        server.set("s.1", .init(run: "s", workflow: "web"), tell: false)
        server.set("a", nil, tell: false)
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 1 }
        server.set("s.2", .init(run: "s", workflow: "web"), tell: false)
        server.change("s.1") { $0.status = status }
        await eventually("the end") { !heard.ended.isEmpty }
        #expect(heard.ended == [Ended(title: "web", outcome: outcome)])
        #expect(heard.last?.board?.count == 1)
        server.stop()
    }

    @Test func whatEndedBetweenTwoAnswersIsNotShown() async {
        server.set("b", .init(run: "two", inForecasts: false), tell: false)
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 1 }
        #expect(heard.last?.board?.rows.map(\.id) == ["one"])
        server.stop()
    }

    @Test func aLateAnswerDoesNotReplaceANewerOne() async {
        server.listDelays = [0, 1.5]
        let heard = await Heard(server)
        await heard.until("a board") { $0.board?.count == 1 }
        server.set("b", .init(run: "two"))  // its answer is held back
        await eventually("asked") { server.count("GET /v1/tasks?") == 2 }
        await heard.feed.reconnect()
        server.set("c", .init(run: "three"), tell: false)
        await heard.until("all three") { $0.board?.count == 3 }
        await pause(2)
        #expect(heard.last?.board?.count == 3)
        server.stop()
    }

    @Test func afterWakingNothingOldIsShown() async {
        let heard = await Heard(server) { $0.starting = 5 }
        await heard.until("a board") { $0.board != nil }
        server.listDelays = [0.5]
        await heard.feed.reconnect()
        await heard.until("no times") { $0.board == nil && $0.connection == .starting }
        await heard.until("a board") { $0.board != nil }
        server.stop()
    }

    @Test func theServersClockCounts() async throws {
        server.clockAhead = 3600
        let heard = await Heard(server)
        await heard.until("a board") { $0.board != nil }
        let snapshot = try #require(heard.last)
        #expect(abs(snapshot.clockOffset - 3600) < 1)
        let row = try #require(snapshot.board?.rows.first)
        #expect(row.state == .running)
        #expect(row.detail.text(at: snapshot.time(at: Date())) == "2–4 min left")
        server.stop()
    }

    @Test func pausesBetweenAttemptsGrow() {
        let timing = Timing()
        var pause = timing.firstRetry
        var all: [Double] = []
        for _ in 0..<7 {
            all.append(pause)
            pause = timing.after(pause)
        }
        #expect(all == [1, 2, 4, 8, 16, 30, 30])
    }
}

@Suite struct StreamParserTests {
    func events(_ pieces: [String]) -> [StreamParser.Message] {
        var parser = StreamParser()
        return pieces.flatMap { $0.utf8.compactMap { parser.push($0) } }
    }

    @Test func messagesInPieces() {
        let found = events(["retry: 2000\nid: 1\nevent: rea", "dy\ndata: {\"a\":", "1}\n", "\n"])
        #expect(found == [.init(event: "ready", data: "{\"a\":1}")])
    }

    @Test func otherLineEndsAndComments() {
        let found = events([": hello\r\n\r\nevent: change\r\ndata: 1\r\ndata: 2\r\n\r\ndata: x\n\n"])
        #expect(found == [.init(event: "change", data: "1\n2"), .init(event: "message", data: "x")])
    }

    @Test func anEndlessLineIsNotKept() {
        var parser = StreamParser()
        for _ in 0..<(StreamParser.longestLine + 100) { _ = parser.push(UInt8(ascii: "x")) }
        #expect(parser.held <= StreamParser.longestLine)
    }
}

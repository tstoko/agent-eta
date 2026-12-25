import Foundation
import Testing

@testable import EtaPillCore

@Suite struct BoardTests {
    let busy: Recorded
    let noHistory: Recorded

    init() throws {
        busy = try .load("busy")
        noHistory = try .load("no_history")
    }

    func text(_ recorded: Recorded, _ run: String) -> String? {
        recorded.board().rows.first { $0.id == run }?.detail.text(at: recorded.now)
    }

    // MARK: recorded answers

    @Test func oneRowPerRunInOrder() {
        let board = busy.board()
        #expect(
            board.rows.map(\.id) == [
                "asked", "same-name", "running", "agents", "outlasted", "first-of-its-kind", "silent",
            ])
        #expect(board.count == 6)
        #expect(board.next?.id == "same-name")
        #expect(board.needsYou)
    }

    @Test func aRangeFromTheServer() {
        #expect(text(busy, "running") == "2–8 min left")
    }

    @Test func aRunWithSeveralOpenTasksUsesTheWorkflowForecast() throws {
        #expect(workflowRuns(busy.tasks.items) == [WorkflowRun(workflowID: "wf-agents", runID: "agents")])
        #expect(text(busy, "agents") == "at least 9 min left")
        var without = busy
        without.workflows = [:]
        #expect(text(without, "agents") == "no estimate")
        #expect(without.board().rows.first { $0.id == "agents" }?.finish == nil)
    }

    @Test func withoutHistoryTheTimeSoFar() {
        #expect(noHistory.board().rows.count == 1)
        #expect(text(noHistory, "first-of-its-kind") == "12 min so far, still learning")
        #expect(noHistory.board().headline(at: noHistory.now) == "Nothing to time yet")
    }

    @Test func beyondHistoryItIsLongerThanUsual() {
        #expect(text(busy, "outlasted") == "48 min so far, longer than usual")
    }

    @Test func blockedNeedsYou() {
        let row = busy.board().rows[0]
        #expect(row.state == .needsYou && row.finish == nil)
        #expect(text(busy, "asked") == "needs you, asked 3 min ago")
    }

    @Test func silentForHalfAnHourIsQuiet() {
        #expect(text(busy, "silent") == "no sign for 34 min")
        #expect(busy.board().rows.last?.state == .quiet)
    }

    @Test func titles() {
        let titles = Dictionary(uniqueKeysWithValues: busy.board().rows.map { ($0.id, $0.title) })
        #expect(titles["agents"] == "five agents")
        #expect(titles["asked"] == "website")
        #expect(titles["outlasted"] == "outlasted.1")
        for run in ["running", "same-name"] {
            let begun = busy.tasks.items.first { $0.runID == run }!.firstStartedAt!
            #expect(titles[run] == "Agent ETA (\(clock(begun, seconds: false, in: utc)))")
        }
    }

    @Test func aRowOpensItsRunInTheDashboard() {
        #expect(
            busy.only("running").board().rows[0].link.absoluteString
                == "http://127.0.0.1:8791/dashboard/runs/running")
        #expect(
            made([item("a", run: "a/b ?ü")]).rows[0].link.absoluteString
                == "http://127.0.0.1:8791/dashboard/runs/a%2Fb%20%3F%C3%BC")
    }

    // MARK: single rules

    @Test func withoutAMedianThereIsNoTime() {
        let row = made([item("a")], ["a": forecast(100, nil, nil)]).rows[0]
        #expect(row.finish == nil)
        #expect(row.detail == .unknown("no estimate"))
    }

    @Test func withoutTheUpperEndItSaysAtLeast() {
        let row = made([item("a")], ["a": forecast(100, 200, nil)]).rows[0]
        #expect(row.detail == .atLeast(low: at(100), middle: at(200)))
    }

    @Test func withoutTheLowerEndOnlyTheUpperOneIsShown() {
        let both = made([item("a"), item("b")], ["a": forecast(nil, 200, 300), "b": forecast(nil, 200, nil)])
        #expect(both.rows[0].detail.text(at: start) == "up to 5 min left")
        #expect(both.rows[1].detail == .unknown("no estimate"))
    }

    @Test func aTaskWithoutForecastHasNoEstimate() {
        #expect(made([item("a")]).rows[0].detail == .unknown("no estimate"))
    }

    @Test(arguments: [
        ("elapsed_exceeds_supported_history", "1 min so far, longer than usual"),
        ("median_beyond_supported_history", "1 min so far, longer than usual"),
        ("no_completed_history", "1 min so far, still learning"),
        ("effective_sample_size_below_minimum", "1 min so far, still learning"),
        ("something_new", "1 min so far, still learning"),
    ])
    func refusals(detail: String, expected: String) {
        let rows = made([item("a")], ["a": refusal("insufficient_history", detail)]).rows
        #expect(rows[0].detail.text(at: start) == expected)
    }

    @Test func timeSoFarLeavesOutPauses() {
        var paused = item("a", startedAgo: 600)
        paused.activeSeconds = 120
        paused.activeSince = at(-60)
        let rows = made([paused], ["a": refusal("insufficient_history", "no_completed_history")]).rows
        #expect(rows[0].detail == .learning(since: at(-180)))
    }

    @Test func waitingForAnotherTaskIsNotWaitingForYou() {
        var blocked = item("a", status: "blocked")
        blocked.waitingFor = [Blocker(status: "running")]
        let row = made([blocked], ["a": refusal("unknown", "blocked_time_unknown")]).rows[0]
        #expect(row.state == .waiting)
        #expect(row.detail == .unknown("waiting, end not known"))
    }

    @Test(arguments: ["pending", "waiting", "retrying"]) func notAtWorkIsWaiting(status: String) {
        #expect(made([item("a", status: status)]).rows[0].state == .waiting)
    }

    @Test func aQuestionKeepsAskingForHours() {
        let asked = made([item("a", status: "blocked", startedAgo: 7200, lastEventAgo: 5400)])
        #expect(asked.rows[0].state == .needsYou)
        #expect(asked.needsYou && asked.count == 1)
        // By then the session is more likely gone than waiting.
        let forgotten = made([item("a", status: "blocked", startedAgo: 40_000, lastEventAgo: 8 * 3600)])
        #expect(forgotten.rows[0].state == .quiet)
        #expect(!forgotten.needsYou)
    }

    @Test func workThatReportsOnlyItsStartIsNotSilentWhileItHasATime() {
        let long = item("a", startedAgo: 2400, lastEventAgo: 2400)
        #expect(made([long], ["a": forecast(100, 200, 300)]).rows[0].state == .running)
        #expect(made([long], ["a": refusal("insufficient_history", "no_comparable_history")]).rows[0].state == .quiet)
        // It gave signs before, so their absence says something.
        let stopped = item("a", startedAgo: 3000, lastEventAgo: 2400)
        #expect(made([stopped], ["a": forecast(100, 200, 300)]).rows[0].state == .quiet)
    }

    @Test func quietBeginsAfterThirtyMinutes() {
        #expect(made([item("a", lastEventAgo: 1799)]).rows[0].state == .running)
        #expect(made([item("a", lastEventAgo: 1800)]).rows[0].state == .quiet)
    }

    @Test func aRunIsQuietOnlyIfAllOfItIs() {
        let two = [item("a", run: "r", lastEventAgo: 4000), item("b", run: "r", lastEventAgo: 10)]
        #expect(made(two).rows[0].state == .running)
    }

    @Test func aRunWithoutWorkflowEndsWithItsLastTask() {
        let two = [item("a", run: "r", key: "first"), item("b", run: "r", key: "second")]
        let known = made(two, ["a": forecast(10, 20, 30), "b": forecast(100, 200, 300)])
        #expect(known.rows.count == 1)
        #expect(known.rows[0].title == "second")
        #expect(known.rows[0].finish == at(200))
        // The end of the run is not known while that of one task is not.
        let partly = made(two, ["b": forecast(100, 200, 300)])
        #expect(partly.rows[0].finish == nil)
    }

    @Test func workInsideAnOpenTaskIsPartOfIt() {
        let nested = [item("outer", run: "r"), item("inner", run: "r", parent: "outer")]
        let board = made(nested, ["outer": forecast(10, 20, 30)])
        #expect(board.rows[0].title == "outer")
        #expect(board.rows[0].finish == at(20))
    }

    @Test func oneBlockedTaskOfSeveralNeedsYou() {
        var blocked = item("b", run: "r", status: "blocked", workflow: "w")
        blocked.idleSince = at(-120)
        let row = made([item("a", run: "r", workflow: "w"), blocked]).rows[0]
        #expect(row.state == .needsYou)
        #expect(row.detail == .asked(since: at(-120)))
    }

    @Test func overdueWorkIsNotNext() {
        let board = made(
            [item("a"), item("b")], ["a": forecast(-30, -20, -10), "b": forecast(100, 200, 300)])
        #expect(board.next?.id == "run-b")
        #expect(board.rows[0].detail.text(at: start) == "taking longer than usual")
    }

    @Test func sameTitleAndSameMinuteGetSeconds() {
        let rows = made([
            item("a", startedAgo: 1, name: "web"), item("b", startedAgo: 2, name: "web"),
            item("c", startedAgo: 1, name: "other"),
        ]).rows
        #expect(Set(rows.map(\.title)).count == 3)
        #expect(rows.contains { $0.title == "other" })
        #expect(rows.allSatisfy { $0.title == "other" || $0.title.count == "web (00:00:00)".count })
    }

    @Test func aTaskWhoseEndWasNotSeenIsNotListed() {
        var lost = item("a")
        lost.endReason = "end_not_observed"
        #expect(made([lost]).rows.isEmpty)
    }
}

import Foundation
import Testing

@testable import EtaPillCore

@Suite struct NoticeTests {
    let done = Ended(title: "web", outcome: .completed)
    let broken = Ended(title: "api", outcome: .failed)

    @Test func greenOrRedForFourSeconds() throws {
        let notice = try #require(Notice.after([done], current: nil, now: start))
        #expect(!notice.failed && notice.text == "web finished" && notice.until == at(4))
        #expect(Notice.after([broken], current: nil, now: start)?.text == "api failed")
    }

    @Test func cancelledAndUnknownHaveNoColour() {
        let quiet = [Ended(title: "a", outcome: .cancelled), Ended(title: "b", outcome: .unknown)]
        #expect(Notice.after(quiet, current: nil, now: start) == nil)
    }

    @Test func aFailureIsNotCoveredByASuccess() {
        #expect(Notice.after([done, broken], current: nil, now: start)?.text == "api failed")
        let red = Notice.after([broken], current: nil, now: start)
        #expect(Notice.after([done], current: red, now: at(2)) == red)
        #expect(Notice.after([done], current: red, now: at(5))?.text == "web finished")
    }

    @Test func severalAtOnce() {
        let two = [done, Ended(title: "docs", outcome: .completed), Ended(title: "x", outcome: .completed)]
        #expect(Notice.after(two, current: nil, now: start)?.text == "web and 2 more finished")
    }

    @Test func withoutNewsTheCurrentOneRunsOut() {
        let green = Notice.after([done], current: nil, now: start)
        #expect(Notice.after([], current: green, now: at(1)) == green)
        #expect(Notice.after([], current: green, now: at(4)) == nil)
    }
}

@Suite struct SnapshotWordingTests {
    @Test func connectionIsSaidInWords() {
        #expect(Snapshot(board: nil, connection: .starting).headline(at: start) == "Starting…")
        #expect(Snapshot(board: nil, connection: .unreachable).headline(at: start) == "Not connected")
    }

    @Test func summaryForVoiceOver() {
        let board = made([item("a"), item("b", status: "blocked")], ["a": forecast(200, 250, 300)])
        #expect(
            Snapshot(board: board, connection: .connected).summary(at: start)
                == "Agent ETA, 2 running, 1 needs you. Next to finish: about 4 min")
        #expect(
            Snapshot(board: made([]), connection: .connected).summary(at: start)
                == "Agent ETA. Nothing running")
        #expect(
            Snapshot(board: nil, connection: .unreachable).summary(at: start) == "Agent ETA. Not connected")
    }
}

@Suite struct DemoTests {
    @Test(arguments: DemoState.allCases) func everyStateHasWhatItShows(state: DemoState) {
        let snapshot = state.snapshot(at: start)
        switch state {
        case .starting, .unreachable: #expect(snapshot.board == nil)
        case .idle: #expect(snapshot.board?.rows.isEmpty == true)
        case .finished, .failed: #expect(Notice.after(snapshot.ended, current: nil, now: start) != nil)
        case .asking: #expect(snapshot.board?.needsYou == true)
        case .many: #expect((snapshot.board?.rows.count ?? 0) > 6)
        case .busy: #expect(snapshot.board?.rows.count == 5 && snapshot.board?.next != nil)
        case .learning: #expect(snapshot.board?.next == nil && snapshot.board?.count == 1)
        case .quiet: #expect(snapshot.board?.count == 0 && snapshot.board?.rows.count == 1)
        }
    }
}

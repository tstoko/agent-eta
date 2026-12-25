import Foundation
import Testing

@testable import EtaPillCore

@Suite struct WordingTests {
    func range(_ low: Double, _ high: Double) -> String {
        Detail.range(low: at(low), high: at(high)).text(at: start)
    }

    @Test(arguments: [
        (3 * 60 + 10, 5 * 60 + 40, "3–6 min left"),
        (43, 88, "40–90 s left"),
        (4260, 7100, "1 h 10 min – 2 h left"),
        (230, 250, "about 4 min left"),
        (240, 240, "about 4 min left"),
        (43, 44, "about 45 s left"),
        (42, 170, "40 s – 3 min left"),
        (80, 150, "1–3 min left"),
        (50 * 60, 59.5 * 60, "50 min – 1 h left"),
        (40 * 60, 80 * 60, "40 min – 1 h 20 min left"),
        (7 * 3600, 9.2 * 3600, "7–10 h left"),
        (3600, 3600, "about 1 h left"),
    ] as [(Double, Double, String)])
    func aRangeIsCoarseAndRoundedOutwards(low: Double, high: Double, expected: String) {
        #expect(range(low, high) == expected)
    }

    @Test func aLowerEndThatHasPassedIsNotShown() {
        #expect(range(-30, 160) == "up to 3 min left")
        #expect(range(2, 4) == "up to 5 s left")
    }

    @Test func afterTheUpperEndThereIsNoTime() {
        #expect(range(-90, 0) == "taking longer than usual")
        #expect(range(-90, -30) == "taking longer than usual")
    }

    @Test func noRangeEverSaysZeroOrLess() {
        for low in stride(from: -100.0, through: 9000, by: 37) {
            for width in [0.0, 1, 4, 29, 61, 600, 4000] {
                let text = range(low, low + width)
                let numbers = text.split { !$0.isNumber }.compactMap { Int($0) }
                #expect(!numbers.contains(0) && !text.contains("-"), "\(text) for \(low), \(width)")
            }
        }
    }

    @Test func withoutAnUpperEnd() {
        let detail = Detail.atLeast(low: at(5 * 60 + 40), middle: at(500))
        #expect(detail.text(at: start) == "at least 5 min left")
        #expect(detail.text(at: at(400)) == "could end any time now")
        #expect(detail.text(at: at(500)) == "taking longer than usual")
    }

    @Test func withoutHistory() {
        #expect(Detail.learning(since: at(-12 * 60 - 20)).text(at: start) == "12 min so far, still learning")
        #expect(Detail.learning(since: at(-20)).text(at: start) == "under 1 min so far, still learning")
        #expect(Detail.learning(since: nil).text(at: start) == "still learning")
    }

    @Test func beyondHistory() {
        #expect(
            Detail.outlasted(since: at(-48 * 60)).text(at: start) == "48 min so far, longer than usual")
        #expect(Detail.outlasted(since: nil).text(at: start) == "longer than usual")
    }

    @Test func blocked() {
        #expect(Detail.asked(since: at(-200)).text(at: start) == "needs you, asked 3 min ago")
        #expect(Detail.asked(since: at(-20)).text(at: start) == "needs you, asked just now")
        #expect(Detail.asked(since: at(5)).text(at: start) == "needs you, asked just now")
        #expect(Detail.asked(since: nil).text(at: start) == "needs you")
    }

    @Test func quiet() {
        #expect(Detail.silent(since: at(-34 * 60)).text(at: start) == "no sign for 34 min")
        #expect(Detail.silent(since: at(-62 * 60)).text(at: start) == "no sign for 1 h 2 min")
        #expect(Detail.silent(since: at(-49 * 3600)).text(at: start) == "no sign for 2 d")
    }

    @Test func unknownIsSaidInWords() {
        #expect(Detail.unknown("no estimate").text(at: start) == "no estimate")
    }

    @Test func headline() {
        let timed = made([item("a")], ["a": forecast(200, 250, 300)])
        #expect(timed.headline(at: start) == "Next to finish: about 4 min")
        #expect(timed.headline(at: at(215)) == "Next to finish: about 35 s")
        #expect(timed.headline(at: at(260)) == "Next to finish: any moment now")
        #expect(timed.headline(at: at(300)) == "Nothing to time yet")
        #expect(made([item("a")]).headline(at: start) == "Nothing to time yet")
        #expect(made([]).headline(at: start) == "Nothing running")
    }

    @Test func headlineSkipsWhatIsOverdue() {
        let two = made(
            [item("a"), item("b")], ["a": forecast(10, 20, 30), "b": forecast(200, 340, 400)])
        #expect(two.headline(at: at(40)) == "Next to finish: about 5 min")
    }
}

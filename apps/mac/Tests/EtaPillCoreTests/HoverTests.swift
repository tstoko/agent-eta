import Testing

@testable import EtaPillCore

@Suite struct HoverTests {
    /// `true` where it is open, for samples of (time, inside).
    func open(_ samples: [(Double, Bool)]) -> [Bool] {
        var hover = Hover()
        return samples.map { hover.update(inside: $0.1, at: $0.0) }
    }

    @Test func opensAfterAMoment() {
        #expect(open([(0, true), (0.05, true), (0.1, true)]) == [false, false, true])
    }

    @Test func passingOverDoesNotOpenIt() {
        #expect(open([(0, true), (0.08, false), (0.12, true), (0.2, true)]) == [false, false, false, false])
    }

    @Test func closesAMomentAfterLeaving() {
        #expect(
            open([(0, true), (0.1, true), (1, false), (1.25, false), (1.3, false)])
                == [false, true, true, true, false])
    }

    @Test func slippingOverTheEdgeKeepsItOpen() {
        #expect(
            open([(0, true), (0.1, true), (1, false), (1.2, true), (1.25, false), (1.5, false)])
                == [false, true, true, true, true, true])
    }

    @Test func aPressKeepsItClosedUntilThePointerHasLeft() {
        var hover = Hover()
        _ = hover.update(inside: true, at: 0)
        hover.hold()
        let later = [(5.0, true), (6, false), (7, true), (7.1, true)].map { hover.update(inside: $0.1, at: $0.0) }
        #expect(later == [false, false, false, true])
    }

    @Test func restsOnlyWhenNothingIsPending() {
        var hover = Hover()
        #expect(hover.isResting)
        _ = hover.update(inside: true, at: 0)
        #expect(!hover.isResting)
        _ = hover.update(inside: false, at: 0.05)
        #expect(hover.isResting)
    }
}

import Foundation
import Testing

@testable import EtaPillCore

@Suite struct ModelsTests {
    @Test func serverTimes() throws {
        #expect(parseTime("2025-12-25T22:00:00Z") == start)
        #expect(parseTime("2025-12-25T22:00:00+00:00") == start)
        let fine = try #require(parseTime("2025-12-25T22:00:00.250000Z"))
        #expect(abs(fine.timeIntervalSince(start) - 0.25) < 0.001)
        #expect(parseTime("2025-12-25T22:00:00.250000+00:00") == fine)
        #expect(parseTime("soon") == nil)
    }
}

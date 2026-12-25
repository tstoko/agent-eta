// The brief green or red when something ends, and what is said about the whole.
import Foundation

public struct Notice: Equatable, Sendable {
    static let lasts: TimeInterval = 4

    public let text: String
    public let failed: Bool
    public let until: Date

    /// What to show after this news. Cancelled and unknown endings have no colour, and a success
    /// does not cover a failure.
    public static func after(_ ended: [Ended], current: Notice?, now: Date) -> Notice? {
        let current = current.flatMap { $0.until > now ? $0 : nil }
        let failures = ended.filter { $0.outcome == .failed }
        let news = failures.isEmpty ? ended.filter { $0.outcome == .completed } : failures
        guard let first = news.first else { return current }
        if let current, current.failed, failures.isEmpty { return current }
        let who = news.count == 1 ? first.title : "\(first.title) and \(news.count - 1) more"
        return Notice(
            text: who + (failures.isEmpty ? " finished" : " failed"), failed: !failures.isEmpty,
            until: now.addingTimeInterval(lasts))
    }
}

extension Snapshot {
    /// The first line of the open panel. `now` is the server's time.
    public func headline(at now: Date) -> String {
        if let board { return board.headline(at: now) }
        return connection == .unreachable ? "Not connected" : "Starting…"
    }

    /// The closed pill, for VoiceOver.
    public func summary(at now: Date) -> String {
        var parts = ["Agent ETA"]
        if let board, board.count > 0 {
            parts.append("\(board.count) running")
            let asking = board.rows.count { $0.state == .needsYou }
            if asking > 0 { parts.append("\(asking) \(asking == 1 ? "needs" : "need") you") }
        }
        return parts.joined(separator: ", ") + ". " + headline(at: now)
    }
}

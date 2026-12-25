import Foundation

/// The state of the sessions and the events waiting to be sent, under the support folder.
/// Claude Code runs several hooks at once; one lock per session makes each see the one before.
public struct Store {
    /// A state untouched for this long belongs to a session nobody will come back to.
    private static let forgetAfter: TimeInterval = 30 * 86_400

    private let root: URL
    private var states: URL { root.appending(path: "state") }
    private var spool: URL { root.appending(path: "spool") }

    public init(root: URL) {
        self.root = root
    }

    public struct Busy: Error {}

    /// A session id that would not make a safe file name is ignored.
    public func update(session: String, _ body: (SessionState?) -> (SessionState?, [WireEvent])) throws {
        guard (1...64).contains(session.utf8.count),
            session.utf8.allSatisfy({ isAllowed($0) })
        else { return }
        try Files.makeFolder(states)
        try Files.makeFolder(spool)
        guard let lock = Files.Lock(states.appending(path: "\(session).lock"), wait: .milliseconds(2_500)) else {
            throw Busy()
        }
        defer { withExtendedLifetime(lock) {} }
        let file = states.appending(path: "\(session).json")
        let before = (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode(SessionState.self, from: $0) }
        let (after, events) = body(before)
        // The events first: after a crash in between, a report is repeated rather than lost.
        try add(events)
        if let after, after != before {
            try Files.write(JSONEncoder().encode(after), to: file)
            if before == nil {
                forgetOldStates()
            }
        }
    }

    private func isAllowed(_ byte: UInt8) -> Bool {
        switch byte {
        case UInt8(ascii: "a")...UInt8(ascii: "z"), UInt8(ascii: "A")...UInt8(ascii: "Z"),
            UInt8(ascii: "0")...UInt8(ascii: "9"), UInt8(ascii: "-"):
            true
        default:
            false
        }
    }

    private struct Waiting: Encodable {
        var event: WireEvent
        var workflowName: String?

        enum CodingKeys: String, CodingKey {
            case event
            case workflowName = "workflow_name"
        }
    }

    /// One file for each event; their names sort by age.
    private func add(_ events: [WireEvent]) throws {
        var now = timespec()
        clock_gettime(CLOCK_REALTIME, &now)
        let microseconds = Int(now.tv_sec) * 1_000_000 + Int(now.tv_nsec) / 1_000
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        for (index, event) in events.enumerated() {
            let name = String(format: "%017ld-%08x.json", microseconds + index, UInt32.random(in: .min ... .max))
            let file = Waiting(event: event, workflowName: event.workflowName)
            try Files.write(encoder.encode(file), to: spool.appending(path: name))
        }
    }

    private func forgetOldStates() {
        let manager = FileManager.default
        let limit = Date(timeIntervalSinceNow: -Self.forgetAfter)
        func old(_ file: URL) -> Bool? {
            (try? manager.attributesOfItem(atPath: file.path)[.modificationDate] as? Date).map { $0 < limit }
        }
        for name in (try? manager.contentsOfDirectory(atPath: states.path)) ?? [] {
            let file = states.appending(path: name)
            // A lock file is never written to: its state says whether the session is in use.
            let state = file.pathExtension == "lock" ? file.deletingPathExtension().appendingPathExtension("json") : file
            if old(state) ?? old(file) ?? false {
                try? manager.removeItem(at: file)
            }
        }
    }
}

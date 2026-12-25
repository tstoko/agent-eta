import Foundation

@testable import EtaHookCore

let projectFolder = "/Users/x/Code/My Project"
let projectID = "cc.my-project.cae117cb"
let epoch = Date(timeIntervalSince1970: 1_780_000_000)

func hookData(_ fields: [String: Any]) -> Data {
    try! JSONSerialization.data(withJSONObject: fields)
}

func hook(_ event: String, _ extra: [String: Any] = [:]) -> HookInput {
    var fields: [String: Any] = ["session_id": "s-1", "cwd": projectFolder, "hook_event_name": event]
    fields.merge(extra) { _, new in new }
    return try! JSONDecoder().decode(HookInput.self, from: hookData(fields))
}

/// One session: the state is carried from hook to hook, ids are numbered.
struct Session {
    var state: SessionState?
    private var ids = 0

    @discardableResult
    mutating func send(_ event: String, at seconds: Double, _ extra: [String: Any] = [:]) -> [WireEvent] {
        var next = ids
        let (state, events) = map(hook(event, extra), state: state, at: epoch + seconds) {
            next += 1
            return "evt-\(next)"
        }
        ids = next
        self.state = state
        return events
    }
}

func types(_ events: [WireEvent]) -> [String] {
    events.map(\.eventType.rawValue)
}

func encoded(_ events: [WireEvent]) -> String {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .prettyPrinted, .withoutEscapingSlashes]
    return String(decoding: try! encoder.encode(events), as: UTF8.self)
}

func object(_ event: WireEvent) -> [String: Any] {
    try! JSONSerialization.jsonObject(with: JSONEncoder().encode(event)) as! [String: Any]
}

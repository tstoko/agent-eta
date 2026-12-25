// Opens a moment after the pointer arrives and closes a moment after it has left.
import Foundation

public struct Hover: Sendable {
    static let openAfter: TimeInterval = 0.1
    static let closeAfter: TimeInterval = 0.3
    /// Sampled times are not exact.
    private static let slack = 1e-6

    public private(set) var isOpen = false
    /// Since when the pointer has been where it asks for a change.
    private var since: TimeInterval?
    private var isHeld = false

    /// `isOpen`: it was opened without the pointer.
    public init(isOpen: Bool = false) { self.isOpen = isOpen }

    /// Nothing will change until the pointer comes in.
    public var isResting: Bool { !isOpen && since == nil && !isHeld }

    /// Closed until the pointer has left: it is being dragged, or something else was opened.
    public mutating func hold() {
        (isOpen, since, isHeld) = (false, nil, true)
    }

    /// Whether it is open now. Call it regularly while it is not resting.
    public mutating func update(inside: Bool, at time: TimeInterval) -> Bool {
        if isHeld {
            isHeld = inside
            return false
        }
        guard inside != isOpen else {
            since = nil
            return isOpen
        }
        let began = since ?? time
        since = began
        if time - began >= (isOpen ? Self.closeAfter : Self.openAfter) - Self.slack {
            isOpen.toggle()
            since = nil
        }
        return isOpen
    }
}

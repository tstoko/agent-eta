// Where the pill is and which way it opens. AppKit coordinates: y grows upwards.
import CoreGraphics

public struct Display: Equatable, Sendable {
    /// Stays the same when the display is plugged in again.
    public let id: String
    /// Without the menu bar and the Dock.
    public let visible: CGRect

    public init(id: String, visible: CGRect) {
        self.id = id
        self.visible = visible
    }
}

public enum Corner: String, CaseIterable, Sendable {
    case bottomRight, bottomLeft, topRight, topLeft

    public var isRight: Bool { self == .bottomRight || self == .topRight }
    public var isTop: Bool { self == .topRight || self == .topLeft }

    init(right: Bool, top: Bool) {
        self = right ? (top ? .topRight : .bottomRight) : (top ? .topLeft : .bottomLeft)
    }
}

/// The place on each display as a share of the free room, so that it survives another resolution.
public struct Placement: Codable, Equatable, Sendable {
    struct Spot: Codable, Equatable, Sendable {
        var x = 1.0
        var y = 0.0
    }

    /// Kept free along the edges.
    public static let margin: CGFloat = 12

    private var display: String?
    private var spots: [String: Spot] = [:]

    public init() {}

    /// Nil without a display. The first display is the main one.
    public func frame(size: CGSize, displays: [Display]) -> CGRect? {
        guard let shown = shown(displays) else { return nil }
        let spot = spots[shown.id] ?? display.flatMap { spots[$0] } ?? Spot()
        let room = room(shown.visible, size)
        func share(_ value: Double) -> CGFloat { value.isFinite ? min(max(value, 0), 1) : 0 }
        let origin = CGPoint(
            x: room.minX + room.width * share(spot.x), y: room.minY + room.height * share(spot.y))
        return CGRect(origin: origin, size: size)
    }

    public mutating func put(_ frame: CGRect, displays: [Display]) {
        let middle = CGPoint(x: frame.midX, y: frame.midY)
        guard let nearest = displays.min(by: { distance(middle, $0.visible) < distance(middle, $1.visible) })
        else { return }
        let room = room(nearest.visible, frame.size)
        func share(_ value: CGFloat, _ low: CGFloat, _ length: CGFloat) -> Double {
            length > 0 ? min(max((value - low) / length, 0), 1) : 0
        }
        display = nearest.id
        spots[nearest.id] = Spot(
            x: share(frame.minX, room.minX, room.width), y: share(frame.minY, room.minY, room.height))
    }

    /// On the display where it is shown.
    public mutating func move(to corner: Corner, displays: [Display]) {
        guard let shown = shown(displays) else { return }
        display = shown.id
        spots[shown.id] = Spot(x: corner.isRight ? 1 : 0, y: corner.isTop ? 1 : 0)
    }

    private func shown(_ displays: [Display]) -> Display? {
        displays.first { $0.id == display } ?? displays.first
    }

    /// Where the lower left corner can be.
    private func room(_ visible: CGRect, _ size: CGSize) -> CGRect {
        CGRect(
            x: visible.minX + Self.margin, y: visible.minY + Self.margin,
            width: max(0, visible.width - 2 * Self.margin - size.width),
            height: max(0, visible.height - 2 * Self.margin - size.height))
    }
}

private func distance(_ point: CGPoint, _ rect: CGRect) -> CGFloat {
    let dx = max(rect.minX - point.x, 0, point.x - rect.maxX)
    let dy = max(rect.minY - point.y, 0, point.y - rect.maxY)
    return dx * dx + dy * dy
}

/// The corner of the pill that stays in place while it opens: the one nearest to the screen's edges.
public func anchor(of pill: CGRect, in visible: CGRect) -> Corner {
    Corner(right: pill.midX >= visible.midX, top: pill.midY > visible.midY)
}

/// The opened panel. Moved only if the screen is too small for it.
public func grown(_ pill: CGRect, to size: CGSize, from corner: Corner, in visible: CGRect) -> CGRect {
    var frame = CGRect(
        x: corner.isRight ? pill.maxX - size.width : pill.minX,
        y: corner.isTop ? pill.maxY - size.height : pill.minY, width: size.width, height: size.height)
    frame.origin.x = max(visible.minX, min(frame.minX, visible.maxX - size.width))
    frame.origin.y = max(visible.minY, min(frame.minY, visible.maxY - size.height))
    return frame
}

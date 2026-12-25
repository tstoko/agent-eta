// The window: above everything, on every Space, and never the one that has the keyboard.
import AppKit
import SwiftUI

final class PillPanel: NSPanel {
    /// Gets mouse events first; true if it took the event.
    var intercept: (NSEvent) -> Bool = { _ in false }

    init() {
        super.init(
            contentRect: CGRect(origin: .zero, size: Metrics.rest),
            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        backgroundColor = .clear
        isOpaque = false
        hasShadow = false
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        animationBehavior = .none
        isMovable = false
        title = "Agent ETA"
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
    /// It may reach over the edge of the screen with its shadow.
    override func constrainFrameRect(_ frame: NSRect, to screen: NSScreen?) -> NSRect { frame }

    override func sendEvent(_ event: NSEvent) {
        if !intercept(event) { super.sendEvent(event) }
    }

    /// Lets a pressed button go without triggering it.
    func releaseButton(like event: NSEvent) {
        let away = NSEvent.mouseEvent(
            with: .leftMouseUp, location: CGPoint(x: -10_000, y: -10_000), modifierFlags: [],
            timestamp: event.timestamp, windowNumber: windowNumber, context: nil,
            eventNumber: event.eventNumber, clickCount: 1, pressure: 0)
        if let away { super.sendEvent(away) }
    }
}

/// Shows a part of the views, which always have the size of the largest panel. So opening only
/// uncovers more of them, and nothing has to be laid out again when the window grows.
final class PillContainer: NSView {
    private let content: NSHostingView<PillView>
    var entered: () -> Void = {}

    init(_ model: PillModel) {
        content = FirstMouseView(rootView: PillView(model: model))
        super.init(frame: CGRect(origin: .zero, size: Metrics.rest))
        content.sizingOptions = []
        content.frame.size = Metrics.canvas
        wantsLayer = true
        addSubview(content)
        addTrackingArea(
            NSTrackingArea(
                rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
    }

    required init?(coder: NSCoder) { nil }

    /// Where the lower left corner of the window lies in the views.
    var origin: CGPoint = .zero {
        didSet { content.setFrameOrigin(CGPoint(x: -origin.x, y: -origin.y)) }
    }

    override func mouseEntered(with event: NSEvent) { entered() }
}

private final class FirstMouseView: NSHostingView<PillView> {
    /// The window is never active, and a click must still count.
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

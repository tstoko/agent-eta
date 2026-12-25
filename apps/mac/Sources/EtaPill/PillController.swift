// Moves, opens and closes the window, and passes on what the feed says.
import AppKit
import EtaPillCore
import SwiftUI

@MainActor
final class PillController: NSObject {
    private let server: URL
    private let demo: DemoState?
    private let feed: Feed
    private let model: PillModel
    private let panel = PillPanel()
    private let container: PillContainer
    private let defaults: UserDefaults
    /// Where the pointer is on the screen.
    var pointer: () -> CGPoint = { NSEvent.mouseLocation }
    var isButtonDown: () -> Bool = { NSEvent.pressedMouseButtons & 1 != 0 }
    private static let placeKey = "placement"

    private var place: Placement
    /// Where the pill is at rest.
    private var pill = CGRect.zero
    private var hover = Hover()
    private var hoverTimer: Timer?
    private var noticeTimer: Timer?
    /// Opened without the pointer; stays until the pointer has been there or it is closed again.
    private var isPinned = false
    private var isMenuOpen = false
    private var isHidden = false
    /// Window and views have the size of the largest panel.
    private var isExpanded = false

    private struct Press {
        var start: CGPoint
        /// From the pointer to the pill's corner.
        var grip: CGSize
        var isDragging = false
    }
    private var press: Press?

    init(server: URL, demo: DemoState?) {
        self.server = server
        self.demo = demo
        feed = Feed(server: server)
        // A demo must not move the real pill.
        defaults = demo == nil ? .standard : UserDefaults(suiteName: "dev.agent-eta.pill.demo")!
        place = defaults.data(forKey: Self.placeKey)
            .flatMap { try? JSONDecoder().decode(Placement.self, from: $0) } ?? Placement()
        model = PillModel(
            snapshot: demo?.snapshot(at: Date()) ?? Snapshot(board: nil, connection: .starting),
            isDemo: demo != nil)
        container = PillContainer(model)
        super.init()
    }

    func start(open: Bool) {
        panel.contentView = container
        panel.intercept = { [weak self] in self?.handle($0) ?? false }
        container.entered = { [weak self] in self?.watchPointer() }
        model.openLink = { [weak self] in self?.follow($0) }
        model.toggle = { [weak self] in self?.toggle() }

        let center = NotificationCenter.default
        center.addObserver(
            self, selector: #selector(screensChanged),
            name: NSApplication.didChangeScreenParametersNotification, object: nil)
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(woke), name: NSWorkspace.didWakeNotification, object: nil)

        settle()
        panel.orderFrontRegardless()
        if open { toggle() }
        if demo != nil {
            show(model.snapshot)
        } else {
            Task { [weak self, feed] in
                for await snapshot in await feed.boards() { self?.show(snapshot) }
            }
        }
    }

    // MARK: news

    private func show(_ snapshot: Snapshot) {
        if snapshot != model.snapshot { model.snapshot = snapshot }
        defer { if model.isOpen { fitWindow(expanded: true) } }  // its height may have changed
        let notice = Notice.after(snapshot.ended, current: model.notice, now: Date())
        if let notice, notice != model.notice {
            announce(notice.text)
            noticeTimer?.invalidate()
            noticeTimer = timer(notice.until.timeIntervalSinceNow, repeats: false) { $0.model.notice = nil }
        }
        if notice != model.notice { model.notice = notice }
        if isHidden, !snapshot.ended.isEmpty {
            isHidden = false
            settle()
            panel.orderFrontRegardless()
        }
    }

    private func announce(_ text: String) {
        NSAccessibility.post(
            element: panel, notification: .announcementRequested,
            userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.medium.rawValue])
    }

    @objc private func woke() {
        guard demo == nil else { return }
        Task { [feed] in await feed.reconnect() }
    }

    // MARK: place

    private var displays: [Display] {
        NSScreen.screens.map { screen in
            let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID
            let uuid = number.flatMap { CGDisplayCreateUUIDFromDisplayID($0)?.takeRetainedValue() }
            let id = uuid.map { CFUUIDCreateString(nil, $0) as String } ?? screen.localizedName
            return Display(id: id, visible: screen.visibleFrame)
        }
    }

    private func visible(around frame: CGRect) -> CGRect {
        let middle = CGPoint(x: frame.midX, y: frame.midY)
        return displays.first { $0.visible.contains(middle) }?.visible ?? displays.first?.visible ?? frame
    }

    /// Closed, and where it belongs.
    private func settle(animated: Bool = false) {
        close(animated: false)
        guard let frame = place.frame(size: Metrics.rest, displays: displays) else { return }
        pill = CGRect(x: frame.minX.rounded(), y: frame.minY.rounded(), width: frame.width, height: frame.height)
        model.corner = anchor(of: pill, in: visible(around: pill))
        fitWindow(expanded: false, animated: animated)
    }

    @objc private func screensChanged() {
        if press?.isDragging != true { settle() }
    }

    private func savePlace() {
        if let data = try? JSONEncoder().encode(place) { defaults.set(data, forKey: Self.placeKey) }
    }

    /// The opened panel, without its shadow.
    private var panelFrame: CGRect {
        grown(pill, to: model.panelSize, from: model.corner, in: visible(around: pill))
    }

    /// The window shows the pill only, or everything around it that an open panel can need. The pill
    /// stays where it is on the screen either way.
    private func fitWindow(expanded: Bool, animated: Bool = false) {
        isExpanded = expanded
        let room = CGSize(
            width: Metrics.canvas.width - 2 * Metrics.shadow, height: Metrics.canvas.height - 2 * Metrics.shadow)
        let inViews = CGPoint(
            x: Metrics.shadow + (model.corner.isRight ? room.width - pill.width : 0),
            y: Metrics.shadow + (model.corner.isTop ? room.height - pill.height : 0))
        var frame = pill
        if expanded {
            // On a screen that is too small for the panel, all of it moves until it can be seen.
            let panel = panelFrame
            let corner = CGPoint(
                x: model.corner.isRight ? pill.maxX - panel.width : pill.minX,
                y: model.corner.isTop ? pill.maxY - panel.height : pill.minY)
            frame = CGRect(
                x: pill.minX - inViews.x + panel.minX - corner.x, y: pill.minY - inViews.y + panel.minY - corner.y,
                width: Metrics.canvas.width, height: Metrics.canvas.height)
        }
        container.origin = expanded ? .zero : inViews
        if animated, !reducesMotion {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.2
                context.timingFunction = CAMediaTimingFunction(name: .easeOut)
                panel.animator().setFrame(frame, display: true)
            }
        } else {
            panel.setFrame(frame, display: true)
        }
    }

    private var reducesMotion: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    // MARK: opening

    /// Follows the pointer until it is gone and everything is closed; at rest nothing runs.
    private func watchPointer() {
        guard hoverTimer == nil else { return }
        hoverTimer = timer(0.05, repeats: true) { $0.followPointer() }
        followPointer()
    }

    private func followPointer() {
        // The end of a press can get lost, for example to the login window.
        if press != nil, !isButtonDown() { _ = endPress() }
        // While a menu is open or a button is pressed, the pointer's place means something else.
        guard !isMenuOpen, press == nil else { return }
        let area = model.isOpen ? panelFrame.insetBy(dx: -4, dy: -4) : pill
        let isInside = area.contains(pointer())
        if isPinned {
            guard isInside else { return }
            isPinned = false
        }
        let shouldOpen = hover.update(inside: isInside, at: ProcessInfo.processInfo.systemUptime)
        if shouldOpen != model.isOpen { shouldOpen ? open() : close(animated: true) }
        if hover.isResting, !model.isOpen {
            hoverTimer?.invalidate()
            hoverTimer = nil
        }
    }

    private func open() {
        fitWindow(expanded: true)
        model.showsPanel = true
        container.layoutSubtreeIfNeeded()
        withAnimation(reducesMotion ? .linear(duration: 0.1) : .snappy(duration: 0.28)) { model.isOpen = true }
    }

    private func close(animated: Bool) {
        isPinned = false
        guard animated else {
            var none = Transaction()
            none.disablesAnimations = true
            withTransaction(none) {
                model.isOpen = false
                model.showsPanel = false
            }
            if isExpanded { fitWindow(expanded: false) }
            return
        }
        // Not a spring: those still move a little when they count as complete.
        withAnimation(reducesMotion ? .linear(duration: 0.1) : .easeOut(duration: 0.2)) {
            model.isOpen = false
        } completion: { [weak self] in
            // It may have been opened again in the meantime.
            guard let self, !model.isOpen, isExpanded else { return }
            model.showsPanel = false
            fitWindow(expanded: false)
            if pill.contains(pointer()) { watchPointer() }
        }
    }

    private func toggle() {
        if model.isOpen {
            hover = Hover()
            close(animated: true)
        } else {
            isPinned = true
            open()
            hover = Hover(isOpen: true)
            watchPointer()
        }
    }

    // MARK: mouse

    private func handle(_ event: NSEvent) -> Bool {
        switch event.type {
        case .rightMouseDown:
            showMenu()
            return true
        case .leftMouseDown where event.modifierFlags.contains(.control):
            showMenu()
            return true
        case .leftMouseDown:
            let mouse = pointer()
            let grip =
                pill.contains(mouse)
                ? CGSize(width: pill.minX - mouse.x, height: pill.minY - mouse.y)
                : CGSize(width: -pill.width / 2, height: -pill.height / 2)
            press = Press(start: mouse, grip: grip)
            return false
        case .leftMouseDragged:
            return drag(event)
        case .leftMouseUp:
            return endPress()
        default:
            return false
        }
    }

    /// True if it was a drag, which is over now.
    private func endPress() -> Bool {
        defer { press = nil }
        guard press?.isDragging == true else { return false }
        place.put(pill, displays: displays)
        savePlace()
        settle(animated: true)
        return true
    }

    private func drag(_ event: NSEvent) -> Bool {
        guard var press else { return false }
        let mouse = pointer()
        if !press.isDragging {
            guard hypot(mouse.x - press.start.x, mouse.y - press.start.y) > 4 else { return false }
            press.isDragging = true
            panel.releaseButton(like: event)
            hover.hold()
            close(animated: false)
        }
        self.press = press
        pill.origin = CGPoint(x: (mouse.x + press.grip.width).rounded(), y: (mouse.y + press.grip.height).rounded())
        panel.setFrameOrigin(pill.origin)
        return true
    }

    private func follow(_ link: URL) {
        hover.hold()
        close(animated: true)
        watchPointer()
        if demo == nil { NSWorkspace.shared.open(link) }
    }

    // MARK: menu

    private func showMenu() {
        isMenuOpen = true
        menu().popUp(positioning: nil, at: pointer(), in: nil)
        isMenuOpen = false
        watchPointer()
    }

    private func menu() -> NSMenu {
        let menu = NSMenu()
        func item(_ title: String, _ action: Selector, _ value: Any? = nil) -> NSMenuItem {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: "")
            item.target = self
            item.representedObject = value
            return item
        }
        menu.addItem(item("Open dashboard", #selector(openDashboard)))
        let corners = NSMenu()
        for (title, corner) in [
            ("Bottom right", Corner.bottomRight), ("Bottom left", .bottomLeft), ("Top right", .topRight),
            ("Top left", .topLeft),
        ] {
            corners.addItem(item(title, #selector(moveToCorner), corner))
        }
        let move = NSMenuItem(title: "Move to corner", action: nil, keyEquivalent: "")
        move.submenu = corners
        menu.addItem(move)
        menu.addItem(item("Hide until something ends", #selector(hide)))
        menu.addItem(.separator())
        menu.addItem(item("Quit", #selector(quit)))
        return menu
    }

    @objc private func openDashboard() {
        follow(URL(string: "/dashboard/", relativeTo: server)!.absoluteURL)
    }

    @objc private func moveToCorner(_ sender: NSMenuItem) {
        guard let corner = sender.representedObject as? Corner else { return }
        place.move(to: corner, displays: displays)
        savePlace()
        hover = Hover()
        settle(animated: true)
    }

    @objc private func hide() {
        hover = Hover()
        close(animated: false)
        isHidden = true
        panel.orderOut(nil)
    }

    @objc private func quit() { NSApplication.shared.terminate(nil) }

    // MARK: timers

    private func timer(
        _ seconds: TimeInterval, repeats: Bool, _ action: @escaping @MainActor (PillController) -> Void
    ) -> Timer {
        let timer = Timer(timeInterval: seconds, repeats: repeats) { [weak self] _ in
            MainActor.assumeIsolated { if let self { action(self) } }
        }
        timer.tolerance = seconds / 10
        RunLoop.main.add(timer, forMode: .common)
        return timer
    }
}

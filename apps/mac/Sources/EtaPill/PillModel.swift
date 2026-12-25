import EtaPillCore
import Foundation
import Observation

/// What the views draw. The controller changes it.
@MainActor @Observable
final class PillModel {
    var snapshot: Snapshot
    var notice: Notice?
    var isOpen = false
    /// Also while it closes, so that the text can fade.
    var showsPanel = false
    /// The corner that stays in place while it opens.
    var corner = Corner.bottomRight
    let isDemo: Bool
    /// Instead of the clock, for pictures.
    let fixedTime: Date?

    @ObservationIgnored var openLink: (URL) -> Void = { _ in }
    /// VoiceOver opens and closes it without the pointer.
    @ObservationIgnored var toggle: () -> Void = {}

    init(snapshot: Snapshot, isDemo: Bool, fixedTime: Date? = nil) {
        self.snapshot = snapshot
        self.isDemo = isDemo
        self.fixedTime = fixedTime
    }

    /// The server's time.
    func time(_ local: Date) -> Date { snapshot.time(at: fixedTime ?? local) }

    var rows: [Row] { snapshot.board?.rows ?? [] }

    var panelSize: CGSize {
        CGSize(
            width: Metrics.panelWidth,
            height: Metrics.panelHeight(
                rows: rows.count, hasLine: notice != nil || snapshot.connection == .unreachable))
    }
}

enum Metrics {
    static let rest = CGSize(width: 44, height: 22)
    static let panelWidth: CGFloat = 300
    static let header: CGFloat = 38
    static let line: CGFloat = 24
    static let row: CGFloat = 42
    static let bottom: CGFloat = 6
    /// Beyond this many rows they scroll, and part of the next one shows that they do.
    static let mostRows = 6
    static let shadow: CGFloat = 24

    static func listHeight(rows: Int) -> CGFloat {
        rows > mostRows ? row * (CGFloat(mostRows) + 0.4) : row * CGFloat(rows)
    }

    static func panelHeight(rows: Int, hasLine: Bool) -> CGFloat {
        header + (hasLine ? line : 0) + (rows > 0 ? listHeight(rows: rows) + bottom : 0)
    }

    /// Room for the largest panel and its shadow. The views always have this size.
    static let canvas = CGSize(
        width: panelWidth + 2 * shadow,
        height: panelHeight(rows: mostRows + 1, hasLine: true) + 2 * shadow)
}

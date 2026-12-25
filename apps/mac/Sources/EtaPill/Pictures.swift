// Draws the real views into image files, on a light and a dark background. Needs no permission to
// record the screen, because nothing is recorded.
import AppKit
import EtaPillCore
import SwiftUI

@MainActor
func drawPictures(into folder: URL) throws {
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    for state in DemoState.allCases {
        let now = Date()
        let picture = HStack(spacing: 0) {
            Scene(state: state, now: now, isDark: false)
            Scene(state: state, now: now, isDark: true)
        }
        try draw(picture, to: folder.appendingPathComponent("\(state.rawValue).png"))
    }
}

/// The closed pill above the open one, each on a piece of made-up desktop.
private struct Scene: View {
    let state: DemoState
    let now: Date
    let isDark: Bool

    var body: some View {
        VStack(alignment: .trailing, spacing: -24) {
            PillView(model: model(isOpen: false))
                .frame(width: Metrics.canvas.width, height: 70, alignment: .bottom).clipped()
            PillView(model: model(isOpen: true))
                .frame(width: Metrics.canvas.width, height: height, alignment: .bottom).clipped()
        }
        .background(
            LinearGradient(
                colors: isDark
                    ? [Color(red: 0.02, green: 0.03, blue: 0.08), Color(red: 0.12, green: 0.1, blue: 0.2)]
                    : [Color(red: 0.98, green: 0.95, blue: 0.88), Color(red: 0.75, green: 0.87, blue: 0.96)],
                startPoint: .top, endPoint: .bottom))
    }

    private var height: CGFloat { model(isOpen: true).panelSize.height + 2 * Metrics.shadow }

    private func model(isOpen: Bool) -> PillModel {
        let model = PillModel(snapshot: state.snapshot(at: now), isDemo: true, fixedTime: now)
        model.notice = Notice.after(model.snapshot.ended, current: nil, now: now)
        model.isOpen = isOpen
        model.showsPanel = isOpen
        return model
    }
}

private struct NoPicture: Error {}

@MainActor
private func draw(_ view: some View, to file: URL) throws {
    let host = NSHostingView(rootView: view)
    host.frame.size = host.fittingSize
    let window = NSWindow(
        contentRect: host.frame, styleMask: .borderless, backing: .buffered, defer: false)
    window.contentView = host
    host.layoutSubtreeIfNeeded()
    RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.1))
    guard
        let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(host.bounds.width) * 2,
            pixelsHigh: Int(host.bounds.height) * 2, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
            isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
    else { throw NoPicture() }
    bitmap.size = host.bounds.size
    host.cacheDisplay(in: host.bounds, to: bitmap)
    guard let png = bitmap.representation(using: .png, properties: [:]) else { throw NoPicture() }
    try png.write(to: file)
}

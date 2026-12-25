// The pill and the panel it becomes. One shape changes its size; both contents lie in it.
import EtaPillCore
import SwiftUI

enum Palette {
    static let black = Color(red: 0.045, green: 0.045, blue: 0.055)
    static let amber = Color(red: 1, green: 0.72, blue: 0.2)
    static let green = Color(red: 0.08, green: 0.5, blue: 0.25)
    static let red = Color(red: 0.78, green: 0.16, blue: 0.16)
    /// The same for text on black.
    static let greenText = Color(red: 0.35, green: 0.85, blue: 0.5)
    static let redText = Color(red: 1, green: 0.5, blue: 0.47)
}

struct PillView: View {
    let model: PillModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        let isOpen = model.isOpen
        let size = isOpen ? model.panelSize : Metrics.rest
        let shape = RoundedRectangle(cornerRadius: isOpen ? 14 : Metrics.rest.height / 2, style: .circular)
        ZStack(alignment: model.corner.alignment) {
            background
            if model.showsPanel {
                PanelContent(model: model)
                    .frame(width: model.panelSize.width, height: model.panelSize.height, alignment: .top)
                    .opacity(isOpen ? 1 : 0)
                    .accessibilityHidden(!isOpen)
            }
            RestContent(model: model)
                .frame(width: Metrics.rest.width, height: Metrics.rest.height)
                .opacity(isOpen ? 0 : 1)
                .accessibilityHidden(isOpen)
        }
        .frame(width: size.width, height: size.height, alignment: model.corner.alignment)
        .clipShape(shape)
        .overlay(shape.strokeBorder(.white.opacity(contrast == .increased ? 0.7 : 0.2), lineWidth: 1))
        .shadow(color: .black.opacity(isOpen ? 0.35 : 0), radius: 10, y: 3)
        .opacity(isOpen || !isFaded ? 1 : (contrast == .increased ? 0.7 : 0.35))
        .frame(
            width: Metrics.canvas.width - 2 * Metrics.shadow,
            height: Metrics.canvas.height - 2 * Metrics.shadow, alignment: model.corner.alignment
        )
        .padding(Metrics.shadow)
        .animation(reduceMotion ? nil : .smooth(duration: 0.25), value: model.panelSize)
        .animation(.easeOut(duration: 0.3), value: model.notice)
        .environment(\.colorScheme, .dark)
    }

    private var isFaded: Bool { model.notice == nil && (model.snapshot.board?.count ?? 0) == 0 }

    private var background: some View {
        ZStack {
            Palette.black
            if let notice = model.notice, !model.isOpen {
                (notice.failed ? Palette.red : Palette.green).transition(.opacity)
            }
        }
    }
}

/// Dot and count.
private struct RestContent: View {
    let model: PillModel

    var body: some View {
        let board = model.snapshot.board
        HStack(spacing: 5) {
            if let notice = model.notice {
                Image(systemName: notice.failed ? "xmark" : "checkmark").font(.system(size: 9, weight: .heavy))
            } else if board == nil {
                Circle().strokeBorder(.white, lineWidth: 1.2).frame(width: 7, height: 7)
            } else {
                Circle().fill(board?.needsYou == true ? Palette.amber : .white).frame(width: 6, height: 6)
            }
            if let board {
                Text(board.count > 99 ? "99+" : "\(board.count)")
                    .font(.system(size: 12, weight: .semibold, design: .rounded))
                    .monospacedDigit()
            } else {
                Text("–").font(.system(size: 12, weight: .semibold, design: .rounded))
            }
        }
        .foregroundStyle(.white)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(model.snapshot.summary(at: model.time(Date())))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { model.toggle() }
    }
}

private struct PanelContent: View {
    let model: PillModel

    var body: some View {
        // Exists only while it can be seen, so nothing ticks at rest.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let now = model.time(context.date)
            VStack(spacing: 0) {
                header(model.snapshot.headline(at: now))
                line
                if model.rows.count > Metrics.mostRows {
                    // Without a bar: dragging it would pick up the pill.
                    ScrollView { rows(now) }.scrollIndicators(.never)
                } else {
                    rows(now)
                }
                Spacer(minLength: 0)
            }
        }
    }

    private func header(_ text: String) -> some View {
        HStack(spacing: 8) {
            Text(text).font(.system(size: 13, weight: .semibold)).monospacedDigit().lineLimit(1)
            Spacer(minLength: 0)
            if model.isDemo {
                Text("demo").font(.system(size: 10, weight: .medium)).padding(.horizontal, 6)
                    .padding(.vertical, 2).background(.white.opacity(0.16), in: Capsule())
            }
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 14)
        .frame(height: Metrics.header)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityAction(named: "Close") { model.toggle() }
    }

    @ViewBuilder private var line: some View {
        if let notice = model.notice {
            Label(notice.text, systemImage: notice.failed ? "xmark.circle.fill" : "checkmark.circle.fill")
                .foregroundStyle(notice.failed ? Palette.redText : Palette.greenText)
                .modifier(LineStyle())
        } else if model.snapshot.connection == .unreachable {
            Text("The server does not answer. Trying again.")
                .foregroundStyle(.white.opacity(0.7))
                .modifier(LineStyle())
        }
    }

    private func rows(_ now: Date) -> some View {
        VStack(spacing: 0) {
            ForEach(model.rows) { row in
                RowView(row: row, detail: row.detail.text(at: now)) { model.openLink(row.link) }
            }
        }
        .padding(.horizontal, 6)
    }
}

private struct LineStyle: ViewModifier {
    func body(content: Content) -> some View {
        content.font(.system(size: 11.5, weight: .medium)).lineLimit(1).truncationMode(.middle)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .frame(height: Metrics.line, alignment: .top)
    }
}

private struct RowView: View {
    let row: Row
    let detail: String
    let open: () -> Void
    @State private var isHovered = false
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        Button(action: open) {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.title).font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(.white.opacity(row.state == .quiet ? 0.7 : 1))
                        .truncationMode(.middle)
                    Text(detail).font(.system(size: 11.5)).monospacedDigit().foregroundStyle(detailColor)
                }
                .lineLimit(1)
                Spacer(minLength: 0)
                Image(systemName: "arrow.up.right").font(.system(size: 9, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.7)).opacity(isHovered ? 1 : 0)
            }
            .padding(.horizontal, 8)
            .frame(height: Metrics.row - 2)
            .background(.white.opacity(isHovered ? 0.1 : 0), in: RoundedRectangle(cornerRadius: 8))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .frame(height: Metrics.row)
        .onHover { isHovered = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(row.title), \(detail)")
        .accessibilityHint("Opens in the dashboard")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { open() }
    }

    private var detailColor: Color {
        if row.state == .needsYou { return Palette.amber }
        return .white.opacity(contrast == .increased ? 0.95 : 0.68)
    }
}

extension Corner {
    var alignment: Alignment {
        switch self {
        case .bottomRight: .bottomTrailing
        case .bottomLeft: .bottomLeading
        case .topRight: .topTrailing
        case .topLeft: .topLeading
        }
    }
}

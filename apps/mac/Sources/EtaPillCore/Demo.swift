// Made-up boards to look at every state without a server. Always labelled as a demo.
import Foundation

public enum DemoState: String, CaseIterable, Sendable {
    case busy, many, learning, asking, quiet, finished, failed, idle, starting, unreachable

    public func snapshot(at now: Date) -> Snapshot {
        var maker = Maker(now: now)
        var ended: [Ended] = []
        switch self {
        case .starting: return Snapshot(board: nil, connection: .starting)
        case .unreachable: return Snapshot(board: nil, connection: .unreachable)
        case .idle: break
        case .learning: maker.add("Agent ETA", began: 12, refusal: "no_comparable_history")
        case .quiet: maker.add("old-experiment", began: 90, heard: 34)
        case .asking:
            maker.add("website", began: 5, asked: 3)
            maker.add("Agent ETA", began: 2, left: (3, 4, 6))
        case .finished, .failed:
            ended = [Ended(title: "website", outcome: self == .failed ? .failed : .completed)]
            maker.add("Agent ETA", began: 2, left: (3, 4, 6))
        case .busy, .many:
            maker.add("Agent ETA", began: 2, left: (3, 4.2, 6))
            maker.add("website", began: 9, left: (12, 17, 25))
            maker.add("nightly import", began: 40, left: (70, 90, 120))
            maker.add("five agents", began: 3, left: (5, 8, nil))
            maker.add("data-cleanup", began: 48, refusal: "elapsed_exceeds_supported_history")
            guard self == .many else { break }
            maker.add("Agent ETA", began: 7, left: (0.7, 1.1, 1.5))
            maker.add("a project with a name that is much too long for one line", began: 1, left: (8, 9, 11))
            maker.add("prototype", began: 12, refusal: "no_completed_history")
            maker.add("old-experiment", began: 90, heard: 34)
        }
        return Snapshot(board: maker.board(), connection: .connected, ended: ended)
    }

    /// Builds the server's answers, so that the rows come about as they do for real ones.
    private struct Maker {
        let now: Date
        var tasks: [TaskItem] = []
        var forecasts: [String: TaskForecast] = [:]

        /// All times in minutes.
        mutating func add(
            _ name: String, began: Double, left: (Double, Double, Double?)? = nil,
            refusal: String? = nil, asked: Double? = nil, heard: Double = 0
        ) {
            let id = "demo-\(tasks.count)"
            func ago(_ minutes: Double) -> Date { now.addingTimeInterval(-60 * minutes) }
            tasks.append(
                TaskItem(
                    taskID: id, runID: id, status: asked == nil ? "running" : "blocked",
                    firstStartedAt: ago(began), lastEventAt: ago(heard), activeSeconds: 0,
                    activeSince: ago(began), idleSince: asked.map(ago), workflowName: name, waitingFor: []))
            forecasts[id] = TaskForecast(
                predictedFinishAt: ["p20": left.map { ago(-$0.0) }, "p50": left.map { ago(-$0.1) }, "p80": left?.2.map { ago(-$0) }],
                reason: refusal == nil ? nil : "insufficient_history", reasonDetail: refusal)
        }

        func board() -> Board {
            EtaPillCore.board(
                tasks: tasks, taskForecasts: forecasts, workflowForecasts: [:], now: now,
                server: URL(string: "http://127.0.0.1:8791")!)
        }
    }
}

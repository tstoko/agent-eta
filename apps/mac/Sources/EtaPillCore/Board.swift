// From the server's answers to what is shown: one row per run, in the order in which it matters.
import Foundation

public enum RowState: Sendable {
    case running, needsYou, waiting, quiet
}

/// What is known about the end. Every time comes from the server or was observed.
public enum Detail: Equatable, Sendable {
    /// 20th to 80th percentile of the finish.
    case range(low: Date, high: Date)
    /// The upper end is beyond what history supports.
    case atLeast(low: Date, middle: Date)
    /// No history. `since`: the start, moved by the pauses, so that it gives the active time.
    case learning(since: Date?)
    /// Longer than comparable work has taken.
    case outlasted(since: Date?)
    /// Blocked until somebody answers.
    case asked(since: Date?)
    case silent(since: Date)
    case unknown(String)
}

public struct Row: Identifiable, Equatable, Sendable {
    /// The run.
    public let id: String
    public internal(set) var title: String
    public let detail: Detail
    public let link: URL
    public let state: RowState
    /// 50th percentile of the finish; nil if there is no time.
    public let finish: Date?
    let started: Date?

    /// Its last known time has passed.
    func isOverdue(at now: Date) -> Bool {
        switch detail {
        case .range(_, let high): high <= now
        case .atLeast(_, let middle): middle <= now
        default: false
        }
    }
}

public struct Board: Equatable, Sendable {
    public let rows: [Row]
    /// Rows at work or waiting; those that gave no sign for long are left out.
    public let count: Int
    /// What finishes next, when the board was made.
    public let next: Row?
    public let needsYou: Bool

    init(rows: [Row], now: Date) {
        self.rows = rows
        count = rows.count { $0.state != .quiet }
        needsYou = rows.contains { $0.state == .needsYou }
        next = Board.next(of: rows, at: now)
    }

    func next(at now: Date) -> Row? { Board.next(of: rows, at: now) }

    private static func next(of rows: [Row], at now: Date) -> Row? {
        rows.filter { $0.finish != nil && !$0.isOverdue(at: now) }.min { $0.finish! < $1.finish! }
    }
}

public struct WorkflowRun: Hashable, Sendable {
    let workflowID: String
    let runID: String
}

/// Runs with several open tasks in a workflow: their end needs a forecast of its own.
func workflowRuns(_ tasks: [TaskItem]) -> [WorkflowRun] {
    grouped(tasks).compactMap { run, open in
        guard open.count > 1, let workflow = open.lazy.compactMap(\.workflowID).first else { return nil }
        return WorkflowRun(workflowID: workflow, runID: run)
    }
}

/// - Parameters:
///   - taskForecasts: by task id.
///   - workflowForecasts: by run id, for `workflowRuns`.
///   - now: by the server's clock.
///   - server: where the dashboard is.
public func board(
    tasks: [TaskItem], taskForecasts: [String: TaskForecast],
    workflowForecasts: [String: WorkflowForecast], now: Date, server: URL,
    timeZone: TimeZone = .current
) -> Board {
    var rows = grouped(tasks).map { run, open in
        row(run, open, taskForecasts, workflowForecasts[run], now, server)
    }
    tellApart(&rows, timeZone)
    rows.sort { a, b in
        let (left, right) = (rank(a), rank(b))
        if left != right { return left < right }
        if left == timed, a.finish != b.finish { return a.finish! < b.finish! }
        if a.started != b.started { return (a.started ?? .distantFuture) < (b.started ?? .distantFuture) }
        return a.id < b.id
    }
    return Board(rows: rows, now: now)
}

private let quietAfter: TimeInterval = 30 * 60
/// A question stays open for as long as somebody may come back to it.
private let forgottenAfter: TimeInterval = 8 * 3600
private let timed = 1

private func rank(_ row: Row) -> Int {
    switch row.state {
    case .needsYou: 0
    case .quiet: 3
    default: row.finish == nil ? 2 : timed
    }
}

private func grouped(_ tasks: [TaskItem]) -> [(run: String, open: [TaskItem])] {
    Dictionary(grouping: tasks.filter { $0.endReason == nil }, by: \.runID)
        .map { (run: $0.key, open: $0.value) }
        .sorted { $0.run < $1.run }
}

private func row(
    _ run: String, _ open: [TaskItem], _ forecasts: [String: TaskForecast],
    _ workflow: WorkflowForecast?, _ now: Date, _ server: URL
) -> Row {
    let isWorkflow = open.count > 1 && open.contains { $0.workflowID != nil }
    let task = lastToFinish(open, forecasts)
    let asking = open.filter(isAsking)
    let steps = isWorkflow ? workflow?.tasks ?? [] : []
    let started = (open.compactMap { $0.firstStartedAt ?? $0.queuedAt } + steps.compactMap(\.startedAt)).min()
    let heard = (open.compactMap(\.lastEventAt) + steps.compactMap(\.finishedAt)).max()

    var state: RowState = open.contains { $0.status == "running" } ? .running : .waiting
    var known: (detail: Detail, finish: Date?)
    if !asking.isEmpty {
        state = .needsYou
        known = (.asked(since: asking.compactMap(\.idleSince).min()), nil)
    } else if isWorkflow {
        known = ending(
            workflow?.predictedFinishAt, workflow?.reason, workflow?.reasonDetail, since: started, now)
    } else {
        let forecast = forecasts[task.taskID]
        known = ending(
            forecast?.predictedFinishAt, forecast?.reason, forecast?.reasonDetail,
            since: activeStart(task, now), now)
    }
    if let heard {
        let silence = now.timeIntervalSince(heard)
        // Some sources report only the start and the end. While such work has a time, silence is normal.
        let isExpected = known.finish != nil && open.contains(where: reportedOnlyItsStart)
        if silence >= (state == .needsYou ? forgottenAfter : quietAfter), !isExpected {
            state = .quiet
            known = (.silent(since: heard), nil)
        }
    }
    let title = open.lazy.compactMap(\.workflowName).first ?? task.taskKey ?? task.taskID
    return Row(
        id: run, title: title, detail: known.detail, link: address(of: run, server), state: state,
        finish: known.finish, started: started)
}

/// A run without a workflow ends with its last task. A task inside an open one is part of it, and
/// a task without a time leaves the end of the run without one.
private func lastToFinish(_ open: [TaskItem], _ forecasts: [String: TaskForecast]) -> TaskItem {
    let ids = Set(open.map(\.taskID))
    let outer = open.filter { $0.parentTaskID.map { !ids.contains($0) } ?? true }
    return (outer.isEmpty ? open : outer).max { a, b in
        func end(_ task: TaskItem) -> Date {
            (forecasts[task.taskID]?.predictedFinishAt["p50"] ?? nil) ?? .distantFuture
        }
        return (end(a), b.taskID) < (end(b), a.taskID)
    }!
}

/// Blocked, and not by another task.
private func isAsking(_ task: TaskItem) -> Bool {
    task.status == "blocked" && task.waitingFor.isEmpty
}

private func reportedOnlyItsStart(_ task: TaskItem) -> Bool {
    guard task.status == "running", let started = task.firstStartedAt else { return false }
    return task.lastEventAt == started
}

/// When it would have started if it had been active all the time.
private func activeStart(_ task: TaskItem, _ now: Date) -> Date? {
    guard let seconds = task.activeSeconds else { return nil }
    return (task.activeSince ?? now).addingTimeInterval(-seconds)
}

private func ending(
    _ times: [String: Date?]?, _ reason: String?, _ detail: String?, since: Date?, _ now: Date
) -> (Detail, Date?) {
    func time(_ name: String) -> Date? { times?[name] ?? nil }
    if let middle = time("p50") {
        if let high = time("p80") { return (.range(low: time("p20") ?? now, high: high), middle) }
        if let low = time("p20") { return (.atLeast(low: low, middle: middle), middle) }
    }
    if reason == "insufficient_history" {
        let beyond = ["elapsed_exceeds_supported_history", "median_beyond_supported_history"]
        return (beyond.contains(detail ?? "") ? .outlasted(since: since) : .learning(since: since), nil)
    }
    return (.unknown(words[detail ?? ""] ?? "no estimate"), nil)
}

private let words = [
    "waiting_time_unknown": "waiting, end not known",
    "blocked_time_unknown": "waiting, end not known",
    "retry_not_started": "waiting for a retry",
    "task_failed": "a step failed, waiting for a retry",
    "upstream_failed": "held up by a failed step",
    "upstream_cancelled": "held up by a cancelled step",
]

private func address(of run: String, _ server: URL) -> URL {
    return URL(string: "/dashboard/runs/\(escaped(run))", relativeTo: server)!.absoluteURL
}

/// Rows of the same title get their start time, with seconds if the minute is the same too.
private func tellApart(_ rows: inout [Row], _ zone: TimeZone) {
    for places in Dictionary(grouping: rows.indices, by: { rows[$0].title }).values where places.count > 1 {
        let starts = places.compactMap { rows[$0].started }
        let minutes = Set(starts.map { clock($0, seconds: false, in: zone) })
        for place in places {
            guard let started = rows[place].started else { continue }
            let time = clock(started, seconds: minutes.count < starts.count, in: zone)
            rows[place].title += " (\(time))"
        }
    }
}

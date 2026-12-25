// Keeps the board current: follows the server's stream and loads again when something changed.
import Foundation

public enum Connection: Sendable {
    case connected
    /// Not there yet, and it is too early to say that it will not come.
    case starting
    case unreachable
}

/// Something that was open and is not any more.
public struct Ended: Equatable, Sendable {
    public enum Outcome: Sendable {
        case completed, failed, cancelled
        /// Nobody saw how it ended.
        case unknown
    }
    public let title: String
    public let outcome: Outcome

    public init(title: String, outcome: Outcome) {
        self.title = title
        self.outcome = outcome
    }
}

public struct Snapshot: Equatable, Sendable {
    /// Nil while the server cannot be asked: what it said before is out of date.
    public let board: Board?
    public let connection: Connection
    /// Since the last snapshot.
    public let ended: [Ended]
    /// Seconds by which the server's clock is ahead of this computer's.
    public let clockOffset: TimeInterval

    public init(board: Board?, connection: Connection, ended: [Ended] = [], clockOffset: TimeInterval = 0) {
        self.board = board
        self.connection = connection
        self.ended = ended
        self.clockOffset = clockOffset
    }

    /// The server's time at a local time.
    public func time(at local: Date) -> Date { local.addingTimeInterval(clockOffset) }
}

public struct Timing: Sendable {
    /// A stream that says nothing for this long is dead; the server sends a heartbeat every 15 s.
    public var silence: TimeInterval = 40
    /// Changes within this time are loaded together.
    public var combine: TimeInterval = 0.5
    /// How often forecasts are asked for again while something runs.
    public var refresh: TimeInterval = 30
    public var firstRetry: TimeInterval = 1
    public var longestRetry: TimeInterval = 30
    /// How long a lost connection may take to come back before the times disappear.
    public var grace: TimeInterval = 2
    /// How long the server may take to start, at login or after waking.
    public var starting: TimeInterval = 20
    /// A connection that lasted this long is replaced at once, others after a pause.
    public var steady: TimeInterval = 5

    public init() {}

    func after(_ pause: TimeInterval) -> TimeInterval { min(pause * 2, longestRetry) }
}

public actor Feed {
    private struct OpenRun {
        var title: String
        /// By id, with the name of the step if it is one.
        var tasks: [String: String?]
    }

    private let server: URL
    private let timing: Timing
    private var output: AsyncStream<Snapshot>.Continuation?
    private var running: Task<Void, Never>?
    private var last: Snapshot?
    private var open: [String: OpenRun] = [:]
    private var clockOffset: TimeInterval = 0
    private var mayBeStartingUntil = Date.distantPast
    private var needsLoad = false
    private var loadedAt: ContinuousClock.Instant?

    public init(server: URL, timing: Timing = Timing()) {
        self.server = server
        self.timing = timing
    }

    /// Begins to follow the server, until nobody listens. For one listener, who gets every snapshot.
    public func boards() -> AsyncStream<Snapshot> {
        precondition(output == nil, "a feed has one listener")
        let (stream, output) = AsyncStream.makeStream(of: Snapshot.self)
        self.output = output
        output.onTermination = { [weak self] _ in Task { [weak self] in await self?.stop() } }
        reconnect()
        return stream
    }

    /// The computer slept: what is shown may be hours old.
    public func reconnect() {
        running?.cancel()
        mayBeStartingUntil = Date(timeIntervalSinceNow: timing.starting)
        publish(Snapshot(board: nil, connection: .starting, clockOffset: clockOffset))
        running = Task { [weak self] in await self?.run() }
    }

    private func stop() { running?.cancel() }

    private func publish(_ snapshot: Snapshot) {
        guard snapshot != last else { return }
        // What ended is said once, so it does not make the next snapshot a different one.
        last = Snapshot(
            board: snapshot.board, connection: snapshot.connection, clockOffset: snapshot.clockOffset)
        output?.yield(snapshot)
    }

    private func publishLost() {
        let connection: Connection = Date() < mayBeStartingUntil ? .starting : .unreachable
        publish(Snapshot(board: nil, connection: connection, clockOffset: clockOffset))
    }

    // MARK: connection

    private func run() async {
        let client = Client(server: server, silence: timing.silence)
        defer { client.close() }
        var pause = timing.firstRetry
        while !Task.isCancelled {
            let began = ContinuousClock.now
            loadedAt = nil
            let grace = Task { [timing] in
                try await Task.sleep(for: .seconds(timing.grace))
                loseUnlessLoaded()
            }
            try? await follow(client)
            grace.cancel()
            guard !Task.isCancelled else { return }
            if loadedAt != nil {
                pause = timing.firstRetry
                if .now - began >= .seconds(timing.steady) { continue }
            }
            publishLost()
            try? await Task.sleep(for: .seconds(pause))
            pause = timing.after(pause)
        }
    }

    private func loseUnlessLoaded() {
        if loadedAt == nil, !Task.isCancelled { publishLost() }
    }

    /// One stream, and the loading it causes. Returns or throws when either cannot go on.
    private func follow(_ client: Client) async throws {
        let (signals, signal) = AsyncStream.makeStream(of: Void.self, bufferingPolicy: .bufferingNewest(1))
        needsLoad = false
        try await withThrowingTaskGroup(of: Void.self) { group in
            defer { group.cancelAll() }
            group.addTask {
                try await client.follow { message in
                    switch message.event {
                    case "ready", "change": await self.ask(signal)
                    case "closing": throw Client.Failure.streamEnded
                    default: break
                    }
                }
            }
            group.addTask {
                for await _ in signals { try await self.loadIfNeeded(client) }
            }
            group.addTask { [timing] in
                while true {
                    try await Task.sleep(for: .seconds(timing.refresh), tolerance: .seconds(timing.refresh / 10))
                    await self.askIfRunning(signal)
                }
            }
            try await group.next()
        }
    }

    private func ask(_ signal: AsyncStream<Void>.Continuation) {
        needsLoad = true
        signal.yield()
    }

    private func askIfRunning(_ signal: AsyncStream<Void>.Continuation) {
        guard let loadedAt, let board = last?.board, board.count > 0 else { return }
        // A change has just caused a load: the next turn is soon enough.
        if .now - loadedAt >= .seconds(timing.refresh / 2) { ask(signal) }
    }

    // MARK: loading

    private func loadIfNeeded(_ client: Client) async throws {
        guard needsLoad else { return }
        if loadedAt != nil { try await Task.sleep(for: .seconds(timing.combine)) }
        needsLoad = false
        try await load(client)
    }

    private func load(_ client: Client) async throws {
        let asked = Date()
        let list = try await client.openTasks()
        let answered = Date()

        var tasks = list.items
        var asOf = list.asOf
        var forecasts: [String: TaskForecast] = [:]
        var workflows: [String: WorkflowForecast] = [:]
        if !tasks.isEmpty {
            let batch = try await client.forecasts(tasks.map(\.taskID))
            (asOf, forecasts) = (batch.asOf, batch.forecasts)
            // The server leaves out what has ended since it was listed.
            tasks.removeAll { forecasts[$0.taskID] == nil }
            for run in workflowRuns(tasks) { workflows[run.runID] = try await client.forecast(run) }
        }
        let board = board(
            tasks: tasks, taskForecasts: forecasts, workflowForecasts: workflows, now: asOf,
            server: server)
        let ended = try await whatEnded(client, now: tasks)

        // Nothing below waits, so an attempt that was given up cannot replace what is newer.
        try Task.checkCancellation()
        learnClock(list.asOf, asked, answered)
        remember(tasks, board)
        loadedAt = .now
        publish(Snapshot(board: board, connection: .connected, ended: ended, clockOffset: clockOffset))
    }

    private func learnClock(_ server: Date, _ asked: Date, _ answered: Date) {
        let local = asked.addingTimeInterval(answered.timeIntervalSince(asked) / 2)
        let offset = server.timeIntervalSince(local)
        // Small differences are the time an answer takes.
        if abs(offset - clockOffset) > 0.5 { clockOffset = abs(offset) > 0.5 ? offset : 0 }
    }

    private func remember(_ tasks: [TaskItem], _ board: Board) {
        let titles = Dictionary(uniqueKeysWithValues: board.rows.map { ($0.id, $0.title) })
        open = [:]
        for task in tasks {
            open[task.runID, default: OpenRun(title: titles[task.runID] ?? task.taskID, tasks: [:])]
                .tasks[task.taskID] = .some(task.taskKey)
        }
    }

    /// Runs that were open and are not any more. Of those that go on: failed steps, and work that was
    /// all there was, like a request in a session where the next one has begun.
    private func whatEnded(_ client: Client, now tasks: [TaskItem]) async throws -> [Ended] {
        let still = Set(tasks.map(\.taskID))
        let runs = Set(tasks.map(\.runID))
        var ended: [Ended] = []
        for (run, before) in open.sorted(by: { $0.key < $1.key }) {
            var outcomes: [Ended.Outcome] = []
            var isOpen = runs.contains(run)
            for (id, step) in before.tasks.sorted(by: { $0.key < $1.key }) where !still.contains(id) {
                guard let task = try await client.task(id) else { continue }
                guard let outcome = task.outcome else {
                    isOpen = true  // only beyond the end of the list
                    continue
                }
                outcomes.append(outcome)
                if runs.contains(run), outcome == .failed || (step == nil && before.tasks.count == 1) {
                    let title = step.map { "\(before.title): \($0)" } ?? before.title
                    ended.append(Ended(title: title, outcome: outcome))
                }
            }
            if !isOpen, let worst = outcomes.max(by: { $0.weight < $1.weight }) {
                ended.append(Ended(title: before.title, outcome: worst))
            }
        }
        return ended
    }
}

extension Ended.Outcome {
    /// Of several steps that ended together, the heaviest stands for the run.
    fileprivate var weight: Int {
        switch self {
        case .completed: 0
        case .cancelled: 1
        case .unknown: 2
        case .failed: 3
        }
    }
}

extension TaskState {
    /// Nil while it is open.
    fileprivate var outcome: Ended.Outcome? {
        switch status {
        case "completed": .completed
        case "failed": .failed
        case "cancelled": .cancelled
        default: endReason == nil ? nil : .unknown
        }
    }
}

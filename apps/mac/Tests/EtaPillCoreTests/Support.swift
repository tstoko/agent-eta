import Foundation

@testable import EtaPillCore

let server = URL(string: "http://127.0.0.1:8791")!
let utc = TimeZone(identifier: "UTC")!

/// Recorded answers; see `Fixtures/README.md`.
struct Recorded: Decodable {
    var tasks: TaskList
    var forecasts: ForecastBatch
    var workflows: [String: WorkflowForecast]

    static func load(_ name: String) throws -> Recorded {
        let url = Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures")!
        return try decode(Recorded.self, from: Data(contentsOf: url))
    }

    var now: Date { tasks.asOf }

    func board(at now: Date? = nil) -> Board {
        EtaPillCore.board(
            tasks: tasks.items, taskForecasts: forecasts.forecasts, workflowForecasts: workflows,
            now: now ?? self.now, server: server, timeZone: utc)
    }

    /// Only this run, with its first open task changed.
    func only(_ run: String, _ change: (inout TaskItem) -> Void = { _ in }) -> Recorded {
        var copy = self
        copy.tasks.items = tasks.items.filter { $0.runID == run }
        change(&copy.tasks.items[0])
        return copy
    }
}

let start = Date(timeIntervalSince1970: 1_766_700_000)

func at(_ seconds: Double) -> Date { start.addingTimeInterval(seconds) }

func item(
    _ id: String, run: String? = nil, status: String = "running", startedAgo: Double? = 60,
    lastEventAgo: Double = 60, name: String? = nil, workflow: String? = nil, key: String? = nil,
    parent: String? = nil
) -> TaskItem {
    TaskItem(
        taskID: id, runID: run ?? "run-\(id)", workflowID: workflow, parentTaskID: parent,
        status: status, queuedAt: nil, firstStartedAt: startedAgo.map { at(-$0) },
        lastEventAt: at(-lastEventAgo), taskKey: key, activeSeconds: startedAgo.map { _ in 0 },
        activeSince: startedAgo.map { at(-$0) }, idleSince: nil, endReason: nil,
        workflowName: name, waitingFor: [])
}

func forecast(_ low: Double?, _ middle: Double?, _ high: Double?) -> TaskForecast {
    TaskForecast(
        predictedFinishAt: ["p20": low.map(at), "p50": middle.map(at), "p80": high.map(at)],
        reason: nil, reasonDetail: nil)
}

func refusal(_ reason: String, _ detail: String) -> TaskForecast {
    TaskForecast(predictedFinishAt: ["p50": nil], reason: reason, reasonDetail: detail)
}

func made(
    _ tasks: [TaskItem], _ forecasts: [String: TaskForecast] = [:],
    _ workflows: [String: WorkflowForecast] = [:]
) -> Board {
    board(
        tasks: tasks, taskForecasts: forecasts, workflowForecasts: workflows, now: start,
        server: server, timeZone: utc)
}

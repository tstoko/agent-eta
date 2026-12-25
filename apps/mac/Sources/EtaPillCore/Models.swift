// The parts of the server's answers that the pill uses. Everything else is ignored.
import Foundation

public struct TaskItem: Decodable, Equatable, Sendable {
    var taskID: String
    var runID: String
    var workflowID: String?
    var parentTaskID: String?
    var status: String
    var queuedAt: Date?
    var firstStartedAt: Date?
    var lastEventAt: Date?
    var taskKey: String?
    /// Active seconds before `activeSince`.
    var activeSeconds: Double?
    var activeSince: Date?
    /// Start of the waiting or blocked interval that is still open.
    var idleSince: Date?
    /// Set while the source has lost sight of the task.
    var endReason: String?
    var workflowName: String?
    /// Unfinished tasks it depends on.
    var waitingFor: [Blocker]

    enum CodingKeys: String, CodingKey {
        case status
        case taskID = "task_id"
        case runID = "run_id"
        case workflowID = "workflow_id"
        case parentTaskID = "parent_task_id"
        case queuedAt = "queued_at"
        case firstStartedAt = "first_started_at"
        case lastEventAt = "last_event_at"
        case taskKey = "task_key"
        case activeSeconds = "active_seconds"
        case activeSince = "active_since"
        case idleSince = "idle_since"
        case endReason = "end_reason"
        case workflowName = "workflow_name"
        case waitingFor = "waiting_for"
    }
}

public struct Blocker: Decodable, Equatable, Sendable {
    var status: String
}

/// How a single task stands.
struct TaskState: Decodable, Sendable {
    var status: String
    var endReason: String?

    enum CodingKeys: String, CodingKey {
        case status
        case endReason = "end_reason"
    }
}

public struct TaskList: Decodable, Sendable {
    var items: [TaskItem]
    var asOf: Date

    enum CodingKeys: String, CodingKey {
        case items
        case asOf = "as_of"
    }
}

public struct TaskForecast: Decodable, Equatable, Sendable {
    /// `p20`, `p50`, `p80`; null is "not known".
    var predictedFinishAt: [String: Date?]
    var reason: String?
    var reasonDetail: String?

    enum CodingKeys: String, CodingKey {
        case reason
        case predictedFinishAt = "predicted_finish_at"
        case reasonDetail = "reason_detail"
    }
}

public struct ForecastBatch: Decodable, Sendable {
    var asOf: Date
    var forecasts: [String: TaskForecast]

    enum CodingKeys: String, CodingKey {
        case forecasts
        case asOf = "as_of"
    }
}

/// Forecast of the rest of one run.
public struct WorkflowForecast: Decodable, Equatable, Sendable {
    struct Step: Decodable, Equatable, Sendable {
        var startedAt: Date?
        var finishedAt: Date?

        enum CodingKeys: String, CodingKey {
            case startedAt = "started_at"
            case finishedAt = "finished_at"
        }
    }

    var predictedFinishAt: [String: Date?]
    var reason: String?
    var reasonDetail: String?
    var tasks: [Step]

    enum CodingKeys: String, CodingKey {
        case reason, tasks
        case predictedFinishAt = "predicted_finish_at"
        case reasonDetail = "reason_detail"
    }
}

// MARK: - decoding

func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
    let decoder = JSONDecoder()
    decoder.dateDecodingStrategy = .custom { decoder in
        let container = try decoder.singleValueContainer()
        let text = try container.decode(String.self)
        guard let date = parseTime(text) else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "not a time")
        }
        return date
    }
    return try decoder.decode(type, from: data)
}

/// The server writes `2025-12-25T22:00:00.123456Z`, or `+00:00`, and leaves out a zero fraction.
func parseTime(_ text: String) -> Date? {
    if let date = try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(text) {
        return date
    }
    return try? Date.ISO8601FormatStyle().parse(text)
}

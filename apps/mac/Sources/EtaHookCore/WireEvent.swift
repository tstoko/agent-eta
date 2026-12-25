import Foundation

/// One event of the canonical schema v1 (packages/schemas/src/eta_schemas/events.py).
public struct WireEvent: Encodable, Equatable, Sendable {
    public enum Kind: String, Encodable, Sendable {
        case runStarted = "run_started"
        case taskStarted = "task_started"
        case taskProgress = "task_progress"
        case taskBlocked = "task_blocked"
        case taskCompleted = "task_completed"
        case taskFailed = "task_failed"
        case taskCancelled = "task_cancelled"
        case runCompleted = "run_completed"
    }

    public var eventID: String
    public var eventType: Kind
    public var runID: String
    public var taskID: String
    public var workflowID: String?
    /// The project folder's name. Not part of the event; it names the workflow.
    public var workflowName: String?
    public var modelID: String?
    public var occurredAt: Date
    public var observedAt: Date
    /// Set for a request whose end was not seen (see `reducer._unverified_end`).
    public var endReason: String?
    /// The size of the prompt; only on the start of a request.
    public var inputBytes: Int?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case eventID = "event_id"
        case runID = "run_id"
        case workflowID = "workflow_id"
        case taskID = "task_id"
        case agentID = "agent_id"
        case sourceType = "source_type"
        case sourceName = "source_name"
        case sourceConfidence = "source_confidence"
        case modelID = "model_id"
        case taskType = "task_type"
        case taskCategory = "task_category"
        case eventType = "event_type"
        case status
        case occurredAt = "occurred_at"
        case observedAt = "observed_at"
        case attributes
    }

    public func encode(to encoder: Encoder) throws {
        let time = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode("1.0", forKey: .schemaVersion)
        try fields.encode(eventID, forKey: .eventID)
        try fields.encode(runID, forKey: .runID)
        try fields.encodeIfPresent(workflowID, forKey: .workflowID)
        try fields.encode(taskID, forKey: .taskID)
        try fields.encode("claude-code", forKey: .agentID)
        try fields.encode("sdk_instrumented", forKey: .sourceType)
        try fields.encode("claude-code-hooks", forKey: .sourceName)
        try fields.encode("observed", forKey: .sourceConfidence)
        try fields.encodeIfPresent(modelID, forKey: .modelID)
        try fields.encode("agent_run", forKey: .taskType)
        try fields.encode("coding_agent_request", forKey: .taskCategory)
        try fields.encode(eventType, forKey: .eventType)
        try fields.encode(occurredAt.formatted(time), forKey: .occurredAt)
        try fields.encode(observedAt.formatted(time), forKey: .observedAt)
        if let endReason {
            try fields.encode("unknown", forKey: .status)
            try fields.encode(["end_reason": endReason], forKey: .attributes)
        } else if let inputBytes {
            try fields.encode(["input_bytes": inputBytes], forKey: .attributes)
        }
    }
}

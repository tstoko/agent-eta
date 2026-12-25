import Foundation

/// The fields of a hook call that are used. Of the prompt only its size is kept, never the text.
/// Everything else Claude Code sends (replies, commands, tool results, error texts, the
/// transcript's path) is not declared here, so that it is never held. https://code.claude.com/docs/en/hooks.md
public struct HookInput: Decodable, Equatable, Sendable {
    public var sessionID: String
    public var event: String
    public var promptID: String?
    public var cwd: String?
    public var model: String?
    public var source: String?
    public var notificationType: String?
    public var toolName: String?
    public var durationMS: Double?
    public var agentID: String?
    public var toModel: String?
    /// How long the prompt is, in bytes of UTF-8.
    public var promptBytes: Int?

    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id"
        case event = "hook_event_name"
        case promptID = "prompt_id"
        case cwd
        case model
        case source
        case notificationType = "notification_type"
        case toolName = "tool_name"
        case durationMS = "duration_ms"
        case agentID = "agent_id"
        case toModel = "to_model"
        case prompt
    }

    /// A field of another kind than expected is left out; it does not spoil the rest.
    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try fields.decode(String.self, forKey: .sessionID)
        event = try fields.decode(String.self, forKey: .event)
        promptID = try? fields.decode(String.self, forKey: .promptID)
        cwd = try? fields.decode(String.self, forKey: .cwd)
        model = try? fields.decode(String.self, forKey: .model)
        source = try? fields.decode(String.self, forKey: .source)
        notificationType = try? fields.decode(String.self, forKey: .notificationType)
        toolName = try? fields.decode(String.self, forKey: .toolName)
        durationMS = try? fields.decode(Double.self, forKey: .durationMS)
        agentID = try? fields.decode(String.self, forKey: .agentID)
        toModel = try? fields.decode(String.self, forKey: .toModel)
        promptBytes = (try? fields.decode(String.self, forKey: .prompt))?.utf8.count
    }
}

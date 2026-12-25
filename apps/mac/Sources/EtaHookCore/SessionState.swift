import Foundation

/// What is remembered about one Claude Code session between hook calls.
public struct SessionState: Codable, Equatable, Sendable {
    public struct Open: Codable, Equatable, Sendable {
        public var taskID: String
        public var startedAt: Date
        public var blockedSince: Date?
        public var lastSeen: Date
    }

    /// The project of the current run: an id and the folder's name, never the path. It is kept
    /// because `cwd` follows Claude's `cd`, and one run belongs to one project.
    public struct Project: Codable, Equatable, Sendable {
        public var workflowID: String
        public var name: String
    }

    public var segment = 1
    public var request = 0
    public var open: Open?
    public var model: String?
    public var lastSent: Date?
    public var ended = false
    public var project: Project?
}

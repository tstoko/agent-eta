import CryptoKit
import Foundation

/// Progress is reported at most this often.
private let progressInterval: TimeInterval = 60

/// One hook call to events. Pure: the state goes in and comes out, time and ids are given.
///
/// One request (from Enter until Claude stops) is one task; a session between start and end is
/// one run; the project folder is the workflow.
public func map(_ input: HookInput, state: SessionState?, at: Date, newID: () -> String)
    -> (SessionState?, [WireEvent])
{
    // A subagent's hooks say nothing about the request's end, and carry the subagent's model.
    let main = input.agentID == nil
    let toolUsed = input.event == "PostToolUse" || input.event == "PostToolUseFailure"
    let remembers = input.event == "SessionStart" || input.event == "PostModelSwitch"
    if !main, !toolUsed, input.event != "PermissionRequest", input.event != "PreToolUse" {
        return (state, [])
    }
    // Without a state only a prompt or the start of a session says something.
    if state == nil, input.event != "UserPromptSubmit", !(remembers && main) {
        return (nil, [])
    }

    var session = state ?? SessionState()
    if state == nil, input.source == "resume" {
        // The state of this session is gone; segment 1 may be on the server already.
        session.segment = Int(at.timeIntervalSince1970)
    }
    if main, let model = usableModel(input.toModel ?? input.model) {
        session.model = model
    }
    var events: [WireEvent] = []

    func emit(
        _ kind: WireEvent.Kind, task: String, occurred: Date? = nil, endReason: String? = nil, inputBytes: Int? = nil
    ) {
        events.append(
            WireEvent(
                eventID: newID(), eventType: kind, runID: "cc.\(input.sessionID).\(session.segment)",
                taskID: task, workflowID: session.project?.workflowID,
                workflowName: kind == .runStarted ? session.project?.name : nil,
                modelID: session.model, occurredAt: occurred ?? at, observedAt: at, endReason: endReason,
                inputBytes: inputBytes))
        session.lastSent = at
    }
    /// The open request's end was not seen: say so, and do not call it finished.
    func close() {
        guard let open = session.open else { return }
        emit(.taskProgress, task: open.taskID, endReason: "end_not_observed")
        session.open = nil
    }
    func block() {
        guard session.open != nil, session.open?.blockedSince == nil else { return }
        session.open?.blockedSince = at
        session.open?.lastSeen = at
        emit(.taskBlocked, task: session.open!.taskID)
    }

    switch input.event {
    case "SessionStart":
        if session.project == nil {
            session.project = project(of: input.cwd)
        }
    case "UserPromptSubmit":
        close()
        if session.ended {
            session.segment += 1
            session.request = 0
            session.ended = false
        }
        if session.project == nil {
            session.project = project(of: input.cwd)
        }
        session.request += 1
        let task = "cc.\(input.sessionID).\(session.segment).\(session.request)"
        session.open = .init(taskID: task, startedAt: at, blockedSince: nil, lastSeen: at)
        if session.request == 1 {
            emit(.runStarted, task: task)
        }
        emit(.taskStarted, task: task, inputBytes: input.promptBytes)
    case "PermissionRequest":
        block()
    case "PreToolUse":
        if input.toolName == "AskUserQuestion" || input.toolName == "ExitPlanMode" {
            block()
        }
    case "PostToolUse", "PostToolUseFailure":
        guard let open = session.open else { break }
        session.open?.lastSeen = at
        if let blockedSince = open.blockedSince {
            // While blocked, a progress report would hide that the end of the waiting is unknown.
            guard main else { break }
            let started = at - max(input.durationMS ?? 0, 0) / 1000
            session.open?.blockedSince = nil
            emit(.taskStarted, task: open.taskID, occurred: max(started, blockedSince))
        } else if session.lastSent.map({ at.timeIntervalSince($0) >= progressInterval }) ?? true {
            emit(.taskProgress, task: open.taskID)
        }
    case "Stop", "StopFailure", "Interrupt":
        guard let open = session.open else { break }
        let kind: WireEvent.Kind =
            input.event == "Stop" ? .taskCompleted : input.event == "StopFailure" ? .taskFailed : .taskCancelled
        emit(kind, task: open.taskID)
        session.open = nil
    case "SessionEnd":
        guard !session.ended else { break }
        close()
        if session.request > 0 {
            emit(.runCompleted, task: "cc.\(input.sessionID).\(session.segment).\(session.request)")
        }
        session.ended = true
        session.project = nil
    default:
        break
    }
    return (session, events)
}

private func usableModel(_ model: String?) -> String? {
    guard let model, !model.isEmpty, model.unicodeScalars.count <= 200, !model.contains("\0") else {
        return nil
    }
    return model
}

/// The workflow of a folder. Claude Code's worktrees belong to the project they were made from.
private func project(of cwd: String?) -> SessionState.Project? {
    guard var path = cwd, path.hasPrefix("/") else { return nil }
    if let worktrees = path.range(of: "/.claude/worktrees/") {
        path = String(path[..<worktrees.lowerBound])
    }
    while path.count > 1, path.hasSuffix("/") {
        path.removeLast()
    }
    guard let folder = path.split(separator: "/").last else { return nil }
    let name = String(String.UnicodeScalarView(folder.unicodeScalars.prefix(200)))
    let words = name.lowercased().split { !($0.isASCII && ($0.isLetter || $0.isNumber)) }
    let slug = words.isEmpty ? "project" : String(words.joined(separator: "-").prefix(40))
    let hash = SHA256.hash(data: Data(path.utf8)).prefix(4).map { String(format: "%02x", $0) }.joined()
    return .init(workflowID: "cc.\(slug).\(hash)", name: name)
}

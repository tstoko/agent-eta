import Foundation
import Testing

@testable import EtaHookCore

@Test func sessionStartSendsNothingAndRemembersTheModel() {
    var session = Session()
    #expect(session.send("SessionStart", at: 0, ["source": "startup", "model": "claude-a"]).isEmpty)
    let events = session.send("UserPromptSubmit", at: 1)
    #expect(events.map(\.modelID) == ["claude-a", "claude-a"])
}

@Test func modelSwitchSendsNothingAndRemembersTheModel() {
    var session = Session()
    session.send("SessionStart", at: 0, ["model": "claude-a"])
    #expect(session.send("PostModelSwitch", at: 1, ["from_model": "claude-a", "to_model": "claude-b"]).isEmpty)
    #expect(session.send("UserPromptSubmit", at: 2).last?.modelID == "claude-b")
}

@Test func anUnseenModelStaysUnknown() {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0)
    #expect(events.map(\.modelID) == [nil, nil])
    #expect(object(events[1])["model_id"] == nil)
}

@Test func firstPromptStartsRunAndTask() {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0)
    #expect(types(events) == ["run_started", "task_started"])
    #expect(events.map(\.runID) == ["cc.s-1.1", "cc.s-1.1"])
    #expect(events.map(\.taskID) == ["cc.s-1.1.1", "cc.s-1.1.1"])
    #expect(events.map(\.workflowID) == [projectID, projectID])
    #expect(events[0].workflowName == "My Project")
    #expect(Set(events.map(\.eventID)).count == 2)
}

@Test func secondPromptStartsOnlyATask() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("Stop", at: 5)
    let events = session.send("UserPromptSubmit", at: 10)
    #expect(types(events) == ["task_started"])
    #expect(events[0].taskID == "cc.s-1.1.2")
}

@Test func theEventsHaveTheCanonicalShape() {
    var session = Session()
    session.send("SessionStart", at: 0, ["model": "claude-a"])
    let event = object(session.send("UserPromptSubmit", at: 0.25)[1])
    #expect(event["schema_version"] as? String == "1.0")
    #expect(event["source_type"] as? String == "sdk_instrumented")
    #expect(event["source_name"] as? String == "claude-code-hooks")
    #expect(event["source_confidence"] as? String == "observed")
    #expect(event["task_type"] as? String == "agent_run")
    #expect(event["task_category"] as? String == "coding_agent_request")
    #expect(event["agent_id"] as? String == "claude-code")
    #expect(event["model_id"] as? String == "claude-a")
    #expect(event["occurred_at"] as? String == "2026-05-28T20:26:40.250Z")
    #expect(event["observed_at"] as? String == "2026-05-28T20:26:40.250Z")
    #expect(event["provider"] == nil)
    #expect(event["status"] == nil)
    #expect(
        Set(event.keys) == [
            "schema_version", "event_id", "run_id", "task_id", "workflow_id", "agent_id", "source_type",
            "source_name", "source_confidence", "task_type", "task_category", "model_id", "event_type",
            "occurred_at", "observed_at",
        ])
}

@Test func aRequestCarriesThePromptsSizeAndNothingOfItsText() {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0, ["prompt": "zebra né"])
    #expect(object(events[1])["attributes"] as? [String: Int] == ["input_bytes": 9])
    #expect(object(events[0])["attributes"] == nil)
    #expect(!encoded(events).contains("zebra"))
    #expect(!String(describing: hook("UserPromptSubmit", ["prompt": "zebra né"])).contains("zebra"))
}

@Test func onlyTheStartOfARequestCarriesASize() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0, ["prompt": "zebra"])
    session.send("PermissionRequest", at: 5)
    let later =
        session.send("PostToolUse", at: 20, ["duration_ms": 1000, "prompt": "zebra"])
        + session.send("Stop", at: 30, ["prompt": "zebra"])
    #expect(types(later) == ["task_started", "task_completed"])
    #expect(later.allSatisfy { object($0)["attributes"] == nil })
}

@Test(arguments: [nil, 7] as [Int?])
func aPromptThatIsNotTextHasNoSize(prompt: Int?) {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0, prompt.map { ["prompt": $0] } ?? [:])
    #expect(types(events) == ["run_started", "task_started"])
    #expect(object(events[1])["attributes"] == nil)
}

@Test(arguments: [
    ("PermissionRequest", "Bash"), ("PreToolUse", "AskUserQuestion"), ("PreToolUse", "ExitPlanMode"),
])
func waitingForTheOwnerBlocksOnce(event: String, tool: String) {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    #expect(types(session.send(event, at: 5, ["tool_name": tool])) == ["task_blocked"])
    #expect(session.send("PermissionRequest", at: 6, ["tool_name": tool]).isEmpty)
}

@Test func anOrdinaryToolAboutToRunSendsNothing() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    #expect(session.send("PreToolUse", at: 5, ["tool_name": "Bash"]).isEmpty)
}

@Test(arguments: ["PostToolUse", "PostToolUseFailure"])
func theToolThatWasWaitedForUnblocksAtTheTimeItStarted(event: String) {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("PermissionRequest", at: 10, ["tool_name": "Bash"])
    let events = session.send(event, at: 40, ["duration_ms": 8000])
    #expect(types(events) == ["task_started"])
    #expect(events[0].occurredAt == epoch + 32)
    #expect(events[0].observedAt == epoch + 40)
}

@Test func aResumeIsNeverBeforeTheBlock() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("PermissionRequest", at: 10)
    #expect(session.send("PostToolUse", at: 11, ["duration_ms": 8000])[0].occurredAt == epoch + 10)
}

@Test func aResumeWithoutADurationIsNow() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("PermissionRequest", at: 10)
    #expect(session.send("PostToolUse", at: 20)[0].occurredAt == epoch + 20)
}

@Test func progressIsSentAtMostOncePerMinute() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    #expect(session.send("PostToolUse", at: 59).isEmpty)
    #expect(types(session.send("PostToolUse", at: 61)) == ["task_progress"])
    #expect(session.send("PostToolUseFailure", at: 100).isEmpty)
    #expect(types(session.send("PostToolUseFailure", at: 121)) == ["task_progress"])
    #expect(session.state?.open?.lastSeen == epoch + 121)
}

/// A progress report while blocked would make the reducer give up on the active time.
@Test func test_subagent_tool_does_not_unblock() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("PermissionRequest", at: 10)
    #expect(session.send("PostToolUse", at: 200, ["agent_id": "sub-1", "duration_ms": 5]).isEmpty)
    #expect(session.state?.open?.blockedSince == epoch + 10)
}

@Test func aSubagentToolCountsAsProgress() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    #expect(types(session.send("PostToolUse", at: 70, ["agent_id": "sub-1"])) == ["task_progress"])
}

/// Hooks inside a subagent report the subagent's model, and its end is not the request's end.
@Test func aSubagentNeitherEndsTheRequestNorChangesItsModel() {
    var session = Session()
    session.send("SessionStart", at: 0, ["model": "claude-a"])
    session.send("UserPromptSubmit", at: 1)
    for event in ["Stop", "StopFailure", "Interrupt", "SessionEnd", "UserPromptSubmit"] {
        #expect(session.send(event, at: 2, ["agent_id": "sub-1"]).isEmpty)
    }
    session.send("PostToolUse", at: 3, ["agent_id": "sub-1", "model": "claude-small"])
    #expect(session.send("Stop", at: 4).map(\.modelID) == ["claude-a"])
}

@Test(arguments: [("Stop", "task_completed"), ("StopFailure", "task_failed"), ("Interrupt", "task_cancelled")])
func theEndOfARequest(event: String, expected: String) {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    let events = session.send(event, at: 9, ["error": "rate_limit", "source": "user"])
    #expect(types(events) == [expected])
    #expect(events[0].taskID == "cc.s-1.1.1")
    #expect(session.state?.open == nil)
    #expect(session.send(event, at: 10).isEmpty)
}

@Test func aStopWhileBlockedOnlyCompletes() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("PermissionRequest", at: 5)
    #expect(types(session.send("Stop", at: 9)) == ["task_completed"])
}

@Test func sessionEndClosesTheOpenRequestAndTheRun() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    let events = session.send("SessionEnd", at: 9, ["reason": "other"])
    #expect(types(events) == ["task_progress", "run_completed"])
    let closing = object(events[0])
    #expect(closing["status"] as? String == "unknown")
    #expect((closing["attributes"] as? [String: String]) == ["end_reason": "end_not_observed"])
    #expect(events.map(\.taskID) == ["cc.s-1.1.1", "cc.s-1.1.1"])
    #expect(session.state?.ended == true)
}

@Test func sessionEndAfterTheLastRequestOnlyCompletesTheRun() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("Stop", at: 1)
    session.send("UserPromptSubmit", at: 2)
    session.send("Stop", at: 3)
    let events = session.send("SessionEnd", at: 9)
    #expect(types(events) == ["run_completed"])
    #expect(events[0].taskID == "cc.s-1.1.2")
    #expect(session.send("SessionEnd", at: 10).isEmpty)
}

@Test func aSessionWithoutARequestSendsNothing() {
    var session = Session()
    session.send("SessionStart", at: 0)
    #expect(session.send("SessionEnd", at: 1).isEmpty)
}

@Test func hooksWithoutAnOpenRequestSendNothing() {
    for event in ["PostToolUse", "PermissionRequest", "Stop", "StopFailure", "Interrupt", "SessionEnd", "Unheard"] {
        var session = Session()
        #expect(session.send(event, at: 0, ["duration_ms": 5]).isEmpty)
        #expect(session.state == nil)
    }
}

/// Claude Code before 2.1.335 reports no cancel.
@Test func test_prompt_after_cancel_closes_the_old_request() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    let events = session.send("UserPromptSubmit", at: 30)
    #expect(types(events) == ["task_progress", "task_started"])
    #expect(events.map(\.taskID) == ["cc.s-1.1.1", "cc.s-1.1.2"])
    #expect((object(events[0])["status"] as? String) == "unknown")
}

@Test func test_resumed_session_gets_a_new_run() {
    var session = Session()
    session.send("UserPromptSubmit", at: 0)
    session.send("SessionEnd", at: 1)
    session.send("SessionStart", at: 100, ["source": "resume"])
    let events = session.send("UserPromptSubmit", at: 101)
    #expect(types(events) == ["run_started", "task_started"])
    #expect(events.map(\.taskID) == ["cc.s-1.2.1", "cc.s-1.2.1"])
}

/// Its state was removed after 30 days: segment 1 may be on the server already.
@Test func aResumeWithoutAStateTakesASegmentNobodyUsed() {
    var session = Session()
    session.send("SessionStart", at: 0, ["source": "resume"])
    #expect(session.send("UserPromptSubmit", at: 1)[0].runID == "cc.s-1.1780000000")
}

@Test func test_worktree_counts_as_its_project() {
    var session = Session()
    let events = session.send(
        "UserPromptSubmit", at: 0, ["cwd": "\(projectFolder)/.claude/worktrees/side-branch/apps/mac"])
    #expect(events[0].workflowID == projectID)
    #expect(events[0].workflowName == "My Project")
}

@Test func theProjectStaysWhenClaudeChangesFolder() {
    var session = Session()
    session.send("SessionStart", at: 0)
    let inside = ["cwd": "\(projectFolder)/packages/schemas"]
    #expect(session.send("UserPromptSubmit", at: 1, inside)[0].workflowID == projectID)
    #expect(session.send("Stop", at: 2, inside)[0].workflowID == projectID)
}

@Test func aFolderNameWithoutLettersStillGivesAnIdentifier() {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0, ["cwd": "/Users/x/Проект"])
    #expect(events[0].workflowID?.hasPrefix("cc.project.") == true)
    #expect(events[0].workflowName == "Проект")
}

@Test func withoutAFolderThereIsNoWorkflow() {
    var session = Session()
    let events = session.send("UserPromptSubmit", at: 0, ["cwd": ""])
    #expect(events[0].workflowID == nil)
    #expect(object(events[0])["workflow_id"] == nil)
}

@Test func aFieldOfAnUnexpectedKindIsIgnored() {
    let input = hook("Stop", ["model": ["id": "x"], "duration_ms": "soon"])
    #expect(input.model == nil && input.durationMS == nil && input.event == "Stop")
}

@Test func test_no_content_leaves_the_mapper() {
    let marker = "SECRETMARKER"
    let content: [String: Any] = [
        "prompt": marker, "last_assistant_message": marker, "tool_input": ["command": marker],
        "tool_response": marker, "transcript_path": "/x/\(marker).jsonl", "error": marker,
        "error_details": marker, "tool_name": marker, "session_title": marker, "duration_ms": 5,
        "permission_suggestions": [marker], "background_tasks": [["command": marker]],
    ]
    var session = Session()
    var everything = ""
    var seconds = 0.0
    for event in [
        "SessionStart", "UserPromptSubmit", "PermissionRequest", "PostToolUse", "PostToolUseFailure",
        "StopFailure", "UserPromptSubmit", "Stop", "UserPromptSubmit", "Interrupt", "SessionEnd",
    ] {
        seconds += 100
        everything += encoded(session.send(event, at: seconds, content))
        everything += String(decoding: try! JSONEncoder().encode(session.state), as: UTF8.self)
            .replacingOccurrences(of: "\\/", with: "/")
    }
    #expect(everything.contains("task_failed"))
    #expect(!everything.contains(marker))
    #expect(!everything.contains("/Users/x"))
}

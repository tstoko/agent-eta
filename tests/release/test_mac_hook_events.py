"""The Mac helper's events are canonical events, and the reducer reads them as meant.

The fixture is what the Swift encoder writes; `FixtureTests.swift` keeps the two the same.
"""

from __future__ import annotations

import json
from pathlib import Path

from eta_api.reducer import TaskState, reduce_run, reduce_task
from eta_schemas import CanonicalEvent, TaskStatus

FIXTURE = Path(__file__).parents[1] / "fixtures" / "mac" / "hook_events.json"
RUN = "cc.s-1.1"


def _events() -> list[CanonicalEvent]:
    return [CanonicalEvent.model_validate(raw) for raw in json.loads(FIXTURE.read_text())]


def _task(number: int) -> TaskState:
    task_id = f"{RUN}.{number}"
    return reduce_task(task_id, RUN, [e for e in _events() if e.task_id == task_id])


def test_the_events_are_canonical_and_of_one_run_and_project() -> None:
    events = _events()
    assert {e.run_id for e in events} == {RUN}
    assert {e.workflow_id for e in events} == {"cc.my-project.cae117cb"}
    assert {e.task_id for e in events} == {f"{RUN}.{n}" for n in range(1, 7)}
    assert len({e.event_id for e in events}) == len(events)
    assert {e.model_id for e in events} == {"claude-a"}
    assert all(e.provider is None for e in events)


def test_waiting_for_a_permission_is_not_active_time() -> None:
    task = _task(1)
    assert task.status is TaskStatus.COMPLETED
    assert task.blocked_seconds == 22
    assert task.active_seconds == 108
    assert task.anomalies == []


def test_the_size_of_the_prompt_is_known_from_the_start() -> None:
    assert _task(1).start_features == {"input_bytes": 21}
    assert _task(2).start_features == {}


def test_failed_and_cancelled_requests() -> None:
    failed, cancelled = _task(2), _task(3)
    assert (failed.status, failed.active_seconds) == (TaskStatus.FAILED, 30)
    assert (cancelled.status, cancelled.active_seconds) == (TaskStatus.CANCELLED, 20)


def test_a_request_without_a_seen_end_is_not_called_finished() -> None:
    for number in (4, 6):
        task = _task(number)
        assert task.end_reason == "end_not_observed"
        assert task.finished_at is None
        assert task.active_duration_seconds is None


def test_the_active_time_of_a_stop_while_blocked_is_unknown() -> None:
    task = _task(5)
    assert task.status is TaskStatus.COMPLETED
    assert task.active_seconds is None


def test_the_run_ends_with_the_session() -> None:
    run = reduce_run(RUN, _events())
    assert run.status == "completed"
    assert run.finished_at is not None
    assert run.workflow_id == "cc.my-project.cae117cb"

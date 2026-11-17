from __future__ import annotations

import itertools
import random

from conftest import ev
from eta_api.reducer import reduce_run, reduce_task
from eta_schemas import CanonicalEvent, TaskStatus


def events(*raws: dict) -> list[CanonicalEvent]:  # type: ignore[type-arg]
    return [CanonicalEvent.model_validate(r) for r in raws]


def test_happy_path_lifecycle() -> None:
    st = reduce_task(
        "task_A",
        "run_01",
        events(
            ev("task_queued", at=0),
            ev("task_started", at=5),
            ev("tool_started", at=6),
            ev("tool_finished", at=9),
            ev("task_completed", at=65),
        ),
    )
    assert st.status is TaskStatus.COMPLETED
    assert st.active_duration_seconds == 60
    assert st.queued_at is not None and st.attempt == 1 and st.anomalies == []


def test_order_independence_over_all_permutations() -> None:
    raws = [
        ev("task_queued", at=0),
        ev("task_started", at=5),
        ev("task_waiting", at=10),
        ev("task_started", at=20),
        ev("task_completed", at=30),
    ]
    expected = reduce_task("task_A", "run_01", events(*raws))
    for perm in itertools.permutations(raws):
        got = reduce_task("task_A", "run_01", events(*perm))
        assert (got.status, got.started_at, got.finished_at) == (
            expected.status,
            expected.started_at,
            expected.finished_at,
        )


def test_terminal_status_does_not_revert_without_new_attempt() -> None:
    st = reduce_task(
        "task_A",
        "run_01",
        events(
            ev("task_started", at=0),
            ev("task_completed", at=10),
            ev("task_started", at=20),
        ),
    )
    assert st.status is TaskStatus.COMPLETED
    assert st.finished_at is not None
    assert len(st.anomalies) == 1 and "after terminal" in st.anomalies[0]


def test_failure_then_retry_then_success() -> None:
    st = reduce_task(
        "task_A",
        "run_01",
        events(
            ev("task_started", at=0, attributes={"attempt": 1}),
            ev("task_failed", at=10, attributes={"attempt": 1}),
            ev("task_retrying", at=11, attributes={"attempt": 2}),
            ev("task_started", at=12, attributes={"attempt": 2}),
            ev("task_completed", at=42, attributes={"attempt": 2}),
        ),
    )
    assert st.status is TaskStatus.COMPLETED
    assert st.attempt == 2
    # duration is for the successful attempt only, never pooled with the failed one
    assert st.active_duration_seconds == 30
    assert st.first_started_at is not None and st.first_started_at < st.started_at  # type: ignore[operator]


def test_retry_without_explicit_attempt_increments() -> None:
    st = reduce_task(
        "task_A",
        "run_01",
        events(
            ev("task_started", at=0),
            ev("task_failed", at=1),
            ev("task_retrying", at=2),
        ),
    )
    assert st.status is TaskStatus.RETRYING and st.attempt == 2 and st.finished_at is None


def test_activity_without_start_does_not_invent_start_time() -> None:
    st = reduce_task("task_A", "run_01", events(ev("task_progress", at=3)))
    assert st.status is TaskStatus.RUNNING
    assert st.started_at is None and st.active_duration_seconds is None


def test_unknown_model_is_not_fabricated() -> None:
    st = reduce_task("task_A", "run_01", events(ev("task_started", at=0)))
    assert st.model_id is None and st.provider is None


def test_dependency_add_and_remove() -> None:
    st = reduce_task(
        "task_C",
        "run_01",
        events(
            ev(
                "dependency_added",
                task_id="task_C",
                at=0,
                attributes={"upstream_task_id": "task_A"},
            ),
            ev(
                "dependency_added",
                task_id="task_C",
                at=1,
                attributes={"upstream_task_id": "task_B"},
            ),
            ev(
                "dependency_removed",
                task_id="task_C",
                at=2,
                attributes={"upstream_task_id": "task_A"},
            ),
        ),
    )
    assert st.upstream_task_ids == {"task_B"}
    assert st.status is TaskStatus.PENDING


def test_run_reducer() -> None:
    raws = [
        ev("run_started", at=0),
        ev("task_started", at=1),
        ev("run_completed", at=50, status="failed"),
    ]
    random.Random(7).shuffle(raws)
    rs = reduce_run("run_01", events(*raws))
    assert rs.status == "failed" and rs.started_at is not None and rs.finished_at is not None

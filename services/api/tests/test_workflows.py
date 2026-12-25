"""Workflow graphs and forecasts against a real database.

History makes durations nearly constant (``steady``), so expected schedules can be worked out by
hand; assertions leave room for the predictor's uncertainty instead of pinning its numbers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from alembic import command
from conftest import T0, ev, make_client
from eta_api.db import Database
from eta_api.deps import get_now
from eta_api.models import Prediction, WorkflowForecast, WorkflowGraphRow
from eta_api.workflows import only_quantiles
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import DBAPIError

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]
DAY = 86_400.0
SECONDS = {"short": 100.0, "medium": 400.0, "long": 1000.0}


class Clock:
    def __init__(self) -> None:
        self.at = DAY

    def __call__(self) -> datetime:
        return T0 + timedelta(seconds=self.at)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def api(db: Database, clock: Clock) -> Iterator[TestClient]:
    with make_client(db) as c:
        assert isinstance(c.app, FastAPI)
        c.app.dependency_overrides[get_now] = clock
        yield c


class Flow:
    """A workspace with history, and shorthands for one workflow in it."""

    def __init__(self, api: TestClient, headers: Headers, clock: Clock) -> None:
        self.api, self.headers, self.clock = api, headers, clock

    def post(self, *events: dict[str, Any]) -> None:
        r = self.api.post("/v1/events", json={"events": list(events)}, headers=self.headers)
        assert r.status_code == 200, r.text

    def learn(self) -> None:
        """Twelve finished runs of each kind of task, within 1% of its nominal duration."""
        events = []
        for kind, seconds in SECONDS.items():
            for i in range(12):
                where = dict(task_id=f"h_{kind}{i}", run_id=f"h_{kind}{i}", **self.kind(kind))
                end = 60.0 * i + seconds * (0.99 + i / 550)
                events.append(ev("task_started", at=60.0 * i, **where))
                events.append(ev("task_completed", at=end, **where))
        self.post(*events)

    @staticmethod
    def kind(kind: str) -> dict[str, Any]:
        return {"task_type": "agent_run", "task_category": kind}

    def task(
        self, event: str, name: str, kind: str = "short", run: str = "r1", **attributes: Any
    ) -> dict[str, Any]:
        """``task_id`` is ``<run>.<name>`` and ``task_key`` is ``name``."""
        return ev(
            event,
            f"{run}.{name}",
            run,
            self.clock.at,
            workflow_id="wf",
            attributes={"task_key": name, **attributes},
            **self.kind(kind),
        )

    def needs(self, down: str, up: str, run: str = "r1", **kw: Any) -> dict[str, Any]:
        edge = {"upstream_task_id": f"{run}.{up}", "task_key": down}
        where = (f"{run}.{down}", run, self.clock.at)
        return ev("dependency_added", *where, workflow_id="wf", attributes=edge, **kw)

    def run_started(self, run: str = "r1") -> dict[str, Any]:
        return ev("run_started", f"{run}.run", run, self.clock.at, workflow_id="wf")

    def put(self, graph: dict[str, Any], match: str | None = None, wf: str = "wf") -> Any:
        headers = self.headers | ({"If-Match": match} if match is not None else {})
        return self.api.put(f"/v1/workflows/{wf}/graph", json=graph, headers=headers)

    def forecast(self, wf: str = "wf", **params: Any) -> dict[str, Any]:
        r = self.api.get(f"/v1/workflows/{wf}/forecast", params=params, headers=self.headers)
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    def task_forecast(self, name: str, run: str = "r1") -> dict[str, Any]:
        r = self.api.get(f"/v1/tasks/{run}.{name}/forecast", headers=self.headers)
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body


@pytest.fixture
def flow(api: TestClient, workspace: MakeWs, clock: Clock) -> Flow:
    f = Flow(api, workspace("wk_a"), clock)
    f.learn()
    return f


def step(key: str, kind: str = "short", **kw: Any) -> dict[str, Any]:
    return {"key": key, "source_type": "sdk_instrumented", **Flow.kind(kind), **kw}


def graph(*tasks: dict[str, Any], deps: str = "", **pools: int) -> dict[str, Any]:
    """``deps`` is written ``a>c b>c``."""
    return {
        "tasks": list(tasks),
        "dependencies": [
            dict(zip(("upstream", "downstream"), d.split(">"), strict=True)) for d in deps.split()
        ],
        "pools": [{"name": n, "capacity": c} for n, c in pools.items()],
    }


DIAMOND = graph(step("a", "medium"), step("b", "long"), step("c"), deps="a>c b>c")


def by_key(f: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["task_key"]: t for t in f["tasks"]}


def near(seconds: float, expected: float) -> bool:
    return abs(seconds - expected) < 0.06 * expected + 1


def offset(f: dict[str, Any], when: str | None) -> float:
    assert when is not None
    then, now = datetime.fromisoformat(when), datetime.fromisoformat(f["as_of"])
    return (then - now).total_seconds()


# --- declaring graphs ----------------------------------------------------------------------------


def test_graph_revisions_and_etags(flow: Flow) -> None:
    first = flow.put(DIAMOND)
    assert first.status_code == 200 and first.headers["ETag"] == '"1"'
    assert (first.json()["revision"], first.json()["changed"]) == (1, True)
    reordered = {k: list(reversed(v)) for k, v in DIAMOND.items()}
    again = flow.put(reordered)
    assert (again.json()["revision"], again.json()["changed"]) == (1, False)

    bigger = {**DIAMOND, "tasks": [*DIAMOND["tasks"], step("d")]}
    blind = flow.put(bigger)
    assert blind.status_code == 409 and blind.json()["detail"]["current_revision"] == 1
    assert flow.put(bigger, match='"1"').json()["revision"] == 2
    stale = flow.put(DIAMOND, match='"1"')
    assert stale.status_code == 409 and stale.headers["ETag"] == '"2"'
    assert flow.put(DIAMOND, match="*").json()["revision"] == 3
    got = flow.api.get("/v1/workflows/wf/graph", headers=flow.headers)
    assert got.headers["ETag"] == '"3"' and len(got.json()["tasks"]) == 3


def test_a_cycle_is_a_conflict_that_names_the_cycle(flow: Flow) -> None:
    r = flow.put(graph(step("a"), step("b"), step("c"), deps="a>b b>c c>a"))
    assert r.status_code == 409
    assert r.json()["detail"]["cycle"] == ["a", "b", "c", "a"]
    assert flow.api.get("/v1/workflows/wf", headers=flow.headers).status_code == 404


def test_other_graph_mistakes_are_named_together(flow: Flow) -> None:
    r = flow.put(graph(step("a"), step("a"), deps="a>a a>ghost"))
    assert r.status_code == 422
    kinds = [i["kind"] for i in r.json()["detail"]["issues"]]
    assert kinds == ["duplicate_task", "self_edge", "unknown_task"]
    pools = {"pools": [{"name": "p", "capacity": 1}, {"name": "p", "capacity": 2}]}
    assert flow.put(pools).status_code == 422
    assert flow.put({"pools": [{"name": "p", "capacity": 0}]}).status_code == 422


def test_create_workflow(flow: Flow) -> None:
    def create(**body: Any) -> Any:
        return flow.api.post("/v1/workflows", json=body, headers=flow.headers)

    r = create(workflow_id="made", name="Made")
    assert r.status_code == 201 and r.json() == {
        "workflow_id": "made",
        "name": "Made",
        "revision": 0,
    }
    assert create(workflow_id="made", name="Again").status_code == 409
    assert create(name="Generated").json()["workflow_id"].startswith("wf_")
    assert flow.put(DIAMOND, wf="made").json()["revision"] == 1
    f = flow.forecast("made")
    assert (f["reason"], f["reason_detail"], f["run_id"]) == ("unknown", "no_run", None)


def test_concurrent_writers_cannot_both_replace_the_same_revision(
    db: Database, workspace: MakeWs
) -> None:
    h = workspace("wk_a")
    with make_client(db) as c:
        url = "/v1/workflows/wf/graph"
        assert c.put(url, json=DIAMOND, headers=h).status_code == 200
        together = Barrier(6)

        def write(i: int) -> int:
            together.wait(timeout=10)
            body = graph(step(f"only{i}"))
            code: int = c.put(url, json=body, headers=h | {"If-Match": '"1"'}).status_code
            return code

        with ThreadPoolExecutor(6) as pool:
            codes = sorted(pool.map(write, range(6)))
        assert codes == [200, 409, 409, 409, 409, 409]
        assert c.get(url, headers=h).json()["revision"] == 2


# --- forecasts -----------------------------------------------------------------------------------


def test_parallel_work_then_a_join(flow: Flow) -> None:
    flow.put(DIAMOND)
    flow.post(
        flow.run_started(),
        flow.task("task_started", "a", "medium"),
        flow.task("task_started", "b", "long"),
        flow.task("task_queued", "c"),
    )
    f = flow.forecast()
    # max(400, 1000) + 100, not 400 + 1000 + 100
    assert near(f["remaining_seconds"]["p50"], 1100)
    assert f["remaining_seconds"]["p50"] < f["remaining_seconds"]["p80"]
    c = by_key(f)["c"]
    assert near(offset(f, c["predicted_start_at"]["p50"]), 1000)
    assert [u["task_key"] for u in c["waiting_for"]] == ["a", "b"]
    assert near(offset(f, c["waiting_for"][0]["predicted_finish_at"]["p50"]), 400)
    assert [t["task_key"] for t in f["critical_path"]["tasks"]] == ["b", "c"]
    assert f["bottlenecks"][0]["task_key"] == "b"
    assert by_key(f)["a"]["criticality"] < 0.3 < 0.7 < by_key(f)["b"]["criticality"]
    assert (f["target_type"], f["run_id"], f["graph_revision"]) == ("workflow", "r1", 1)
    assert f["confidence_label"] == "limited_history"
    assert any("independent" in a for a in f["assumptions"])
    assert any("unlimited capacity" in a for a in f["assumptions"])
    # The run's synthetic "<run_id>.run" entry is not a task.
    assert {t["task_id"] for t in f["tasks"]} == {"r1.a", "r1.b", "r1.c"}


def test_task_endpoint_tells_when_a_waiting_task_starts_and_what_it_waits_for(
    flow: Flow, db: Database
) -> None:
    flow.post(
        flow.task("task_started", "a", "medium"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a"),
    )
    f = flow.task_forecast("b")
    assert f["reason"] is None and f["status"] == "pending"
    assert near(offset(f, f["predicted_start_at"]["p50"]), 400)
    assert near(f["remaining_seconds"]["p50"], 500)
    assert near(f["active_remaining_seconds"]["p50"], 100)
    [a] = f["waiting_for"]
    assert (a["task_id"], a["status"]) == ("r1.a", "running")
    assert near(offset(f, a["predicted_finish_at"]["p50"]), 400)
    with db.sessionmaker() as s:
        p = s.get(Prediction, f["prediction_id"])
        assert p is not None and p.start_seconds is not None and p.waiting_for is not None
        assert near(p.start_seconds["p50"], 400) and near(p.remaining_seconds["p50"] or 0, 500)
        assert p.waiting_for[0]["task_id"] == "r1.a"
    # A running task is forecast identically by both endpoints.
    alone, whole = flow.task_forecast("a"), by_key(flow.forecast())["a"]
    assert alone["remaining_seconds"] == whole["remaining_seconds"]
    assert alone["predicted_start_at"]["p50"] is None and alone["waiting_for"] == []


def test_waiting_status_with_an_unfinished_dependency_is_forecast(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a", "medium"),
        flow.task("task_waiting", "b"),
        flow.needs("b", "a"),
    )
    assert near(flow.task_forecast("b")["remaining_seconds"]["p50"], 500)


def test_waiting_although_every_dependency_finished_is_unknown(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a"),
        flow.task("task_completed", "a"),
        flow.task("task_waiting", "b"),
        flow.needs("b", "a"),
        flow.task("task_queued", "c"),
        flow.needs("c", "b"),
    )
    b, f = flow.task_forecast("b"), flow.forecast()
    assert (b["reason"], b["reason_detail"]) == ("unknown", "waiting_time_unknown")
    assert b["predicted_finish_at"]["p50"] is None and b["active_remaining_seconds"]["p50"] > 0
    c = by_key(f)["c"]
    assert (c["reason"], c["reason_detail"]) == ("unknown", "upstream_unpredictable")
    assert c["limited_by"][0]["task_key"] == "b"
    assert f["remaining_seconds"]["p50"] is None and f["reason_detail"] == "waiting_time_unknown"


def test_failure_then_retry_revises_everything_downstream(flow: Flow) -> None:
    flow.put(DIAMOND)
    flow.post(
        flow.run_started(),
        flow.task("task_started", "a", "medium"),
        flow.task("task_started", "b", "long"),
    )
    before = flow.forecast()
    assert before["changes"][0]["kind"] == "first_forecast" and before["previous"] is None
    flow.clock.at += 300
    flow.post(flow.task("task_failed", "a", "medium"))
    failed = flow.forecast()
    assert failed["remaining_seconds"]["p50"] is None
    assert (failed["reason"], failed["reason_detail"]) == ("blocked", "task_failed")
    c = by_key(failed)["c"]
    assert (c["reason"], c["reason_detail"]) == ("blocked", "upstream_failed")
    assert c["predicted_start_at"]["p50"] is None
    assert [x["task_key"] for x in c["limited_by"]] == ["a"]
    assert near(by_key(failed)["b"]["remaining_seconds"]["p50"], 700)  # unaffected
    [change] = [x for x in failed["changes"] if x["kind"] == "task_status"]
    assert (change["task_key"], change["detail"]) == ("a", "running -> failed")
    assert failed["previous"]["forecast_id"] == before["forecast_id"]
    assert "c" in [t["task_key"] for t in failed["affected_tasks"]]

    flow.clock.at += 500  # the rerun starts late, so that it now decides the finish
    flow.post(flow.task("task_retrying", "a", "medium"))
    announced = by_key(flow.forecast())
    assert announced["a"]["reason_detail"] == "retry_not_started"
    assert announced["c"]["reason_detail"] == "upstream_unpredictable"
    flow.post(flow.task("task_started", "a", "medium"))
    rerun = flow.forecast()
    assert by_key(rerun)["a"]["attempt"] == 2
    assert near(rerun["remaining_seconds"]["p50"], 500)  # a: 400, then c: 100
    assert [t["task_key"] for t in before["critical_path"]["tasks"]] == ["b", "c"]
    assert [t["task_key"] for t in rerun["critical_path"]["tasks"]] == ["a", "c"]


def test_changed_finish_is_reported_with_its_size(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a", "medium"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a"),
    )
    flow.forecast()
    flow.clock.at += 100
    quiet = flow.forecast()
    assert [c["kind"] for c in quiet["changes"]] == ["time_elapsed"]
    assert abs(quiet["p50_shift_seconds"]) < 1 and quiet["affected_tasks"] == []
    flow.post(flow.task("task_queued", "x", "long"), flow.needs("b", "x"))
    late = flow.forecast()
    assert [c["kind"] for c in late["changes"]] == ["task_added", "dependency_added"]
    assert late["changes"][1]["detail"] == "x -> b"
    assert near(late["p50_shift_seconds"], 1100 - 400)


def test_capacity_delays_and_its_change_is_explained(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a", "medium", resource_pool="gpu"),
        flow.task("task_queued", "b", resource_pool="gpu"),
    )
    assert flow.forecast()["reason_detail"] == "no_graph"
    assert flow.task_forecast("b")["reason_detail"] == "start_time_unknown"
    flow.put({"pools": [{"name": "gpu", "capacity": 1}]})
    tight = flow.forecast()
    assert near(tight["remaining_seconds"]["p50"], 500)
    assert by_key(tight)["b"]["slot_wait_share"] == 1.0
    assert by_key(tight)["a"]["criticality"] == 1.0
    assert "capacity_changed" in [c["kind"] for c in tight["changes"]]
    assert near(flow.task_forecast("b")["remaining_seconds"]["p50"], 500)
    flow.put({"pools": [{"name": "gpu", "capacity": 2}]}, match='"1"')
    wide = flow.forecast()
    assert near(by_key(wide)["b"]["remaining_seconds"]["p50"], 100)
    [change] = [c for c in wide["changes"] if c["kind"] == "capacity_changed"]
    assert change["detail"] == "gpu: 1 -> 2"
    assert any("only this run's" in a for a in wide["assumptions"])


def test_declared_steps_are_forecast_before_they_are_reported(flow: Flow) -> None:
    flow.put(DIAMOND)
    flow.post(flow.run_started(), flow.task("task_started", "b", "long"))
    f = flow.forecast()
    c = by_key(f)["c"]
    assert c["planned"] and c["task_id"] is None and near(c["remaining_seconds"]["p50"], 1100)
    assert any("not reported yet" in a and "a, c" in a for a in f["assumptions"])
    flow.post(flow.task("task_queued", "c"))
    later = flow.forecast()
    assert not by_key(later)["c"]["planned"]
    assert [x["kind"] for x in later["changes"]] == ["task_reported"]


def test_a_declared_step_is_compared_with_its_own_workflow_first(flow: Flow) -> None:
    events = []
    for wf, seconds in (("wf", 1000.0), ("other", 100.0)):
        for i in range(20):
            where = dict(task_id=f"{wf}{i}", run_id=f"{wf}{i}", workflow_id=wf, **flow.kind("x"))
            events.append(ev("task_started", at=60.0 * i, **where))
            events.append(ev("task_completed", at=61.0 * i + seconds, **where))
    flow.post(*events)
    flow.put(graph(step("a", "x")))
    flow.post(flow.run_started())
    assert flow.forecast()["remaining_seconds"]["p50"] > 900


def test_a_declared_step_the_run_went_past_is_not_waited_for(flow: Flow) -> None:
    flow.put(graph(step("a", "long"), step("b", "long"), step("c"), deps="a>b b>c"))
    flow.post(flow.run_started(), flow.task("task_started", "c"))
    f = flow.forecast()
    assert near(f["remaining_seconds"]["p50"], 100)
    assert by_key(f)["a"]["reason_detail"] == "overtaken_by_a_dependent_task"
    assert any("overtaken" in a and "a, b" in a for a in f["assumptions"])


def test_missing_history_affects_only_dependents(flow: Flow) -> None:
    new = {"task_type": "tool_call", "task_category": "never-seen"}
    flow.put(
        graph(
            step("a", "medium"),
            {"key": "new", "source_type": "sdk_instrumented", **new},
            step("after"),
            step("other"),
            deps="a>new new>after a>other",
        )
    )
    flow.post(flow.run_started(), flow.task("task_started", "a", "medium"))
    f = flow.forecast()
    t = by_key(f)
    assert near(offset(f, t["new"]["predicted_start_at"]["p50"]), 400)
    assert t["new"]["predicted_finish_at"]["p50"] is None
    assert t["new"]["reason"] == "insufficient_history"
    assert t["after"]["reason_detail"] == "upstream_unpredictable"
    assert near(t["other"]["remaining_seconds"]["p50"], 500)
    assert f["reason"] == "insufficient_history"
    assert [x["task_key"] for x in f["limited_by"]] == ["new"]


def test_quantiles_beyond_history_are_null_and_say_because_of_what(
    flow: Flow, clock: Clock
) -> None:
    # Six completions support P50 and P80 but not P90.
    where = {"task_type": "agent_run", "source_type": "manual", "task_category": "rare"}
    for i in range(6):
        name = {"task_id": f"m{i}", "run_id": f"m{i}", **where}
        flow.post(
            ev("task_started", at=60 * i, **name), ev("task_completed", at=60 * i + 50 + i, **name)
        )
    live = {"workflow_id": "wf", **where}
    flow.post(
        ev("task_started", "x", "r1", clock.at, **live),
        ev("task_queued", "y", "r1", clock.at, **live),
        ev(
            "dependency_added",
            "y",
            "r1",
            clock.at,
            attributes={"upstream_task_id": "x"},
            **live,
        ),
    )
    f = flow.forecast()
    assert f["remaining_seconds"]["p50"] is not None and f["remaining_seconds"]["p90"] is None
    assert f["reason"] is None and 0.6 < f["support"] < 0.95
    assert {x["task_id"] for x in f["limited_by"]} == {"x", "y"}
    assert f["limited_by"][0]["reason_detail"] == "beyond_supported_history"


# --- what belongs to the graph -------------------------------------------------------------------


def test_runs_of_one_workflow_are_never_mixed(flow: Flow) -> None:
    flow.put(DIAMOND)
    flow.post(flow.run_started("r1"), flow.task("task_started", "b", "long", run="r1"))
    flow.clock.at += 800
    flow.post(
        flow.run_started("r2"),
        flow.task("task_started", "a", "medium", run="r2"),
        flow.task("task_started", "b", "long", run="r2"),
    )
    latest, older = flow.forecast(), flow.forecast(run_id="r1")
    assert latest["run_id"] == "r2" and older["run_id"] == "r1"
    assert near(latest["remaining_seconds"]["p50"], 1100)
    assert near(by_key(older)["b"]["remaining_seconds"]["p50"], 200)
    assert by_key(older)["a"]["planned"]  # r2's task a is not borrowed
    assert latest["changes"][0]["kind"] == older["changes"][0]["kind"] == "first_forecast"
    r = flow.api.get(
        "/v1/workflows/wf/forecast", params={"run_id": "h_short1"}, headers=flow.headers
    )
    assert r.status_code == 404  # exists, but is not a run of this workflow


def test_nesting_does_not_constrain_and_is_not_counted_twice(flow: Flow) -> None:
    def child(event: str, name: str, kind: str) -> dict[str, Any]:
        return {**flow.task(event, name, kind), "parent_task_id": "r1.a"}

    flow.post(
        flow.task("task_started", "a", "medium"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a"),
        child("task_started", "inner", "long"),
        child("task_started", "broken", "short"),
        child("task_failed", "broken", "short"),
    )
    f = flow.forecast()
    assert near(f["remaining_seconds"]["p50"], 500)
    inner = by_key(f)["inner"]
    assert not inner["counts_towards_completion"] and near(inner["remaining_seconds"]["p50"], 1000)
    assert "broken" not in by_key(f) and f["omitted_finished_tasks"] == 1
    assert any("nested" in a for a in f["assumptions"])
    flow.post(flow.task("task_completed", "a", "medium"))
    orphan = flow.forecast()  # still running although its parent ended: now it counts
    assert near(orphan["remaining_seconds"]["p50"], 1000)


def test_inferred_dependencies_are_shown_but_do_not_constrain(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a", "long"),
        flow.task("task_started", "x", "medium"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a", source_confidence="inferred"),
        flow.needs("b", "x"),
    )
    f = flow.forecast()
    assert near(by_key(f)["b"]["remaining_seconds"]["p50"], 500)
    edges = {e["upstream"]["task_key"]: e for e in f["dependencies"]}
    assert (edges["a"]["provenance"], edges["a"]["constrains"]) == (
        "inferred_low_confidence",
        False,
    )
    assert edges["x"]["constrains"]
    assert any("ignored" in a for a in f["assumptions"])


def test_dependency_on_a_task_that_was_never_reported(flow: Flow) -> None:
    flow.post(
        flow.task("task_queued", "b"),
        flow.needs("b", "ghost"),
        flow.task("task_started", "a", "medium"),
        flow.needs("c", "a"),
    )
    b = flow.task_forecast("b")
    assert (b["reason"], b["reason_detail"]) == ("unknown", "upstream_unpredictable")
    assert b["limited_by"][0]["task_id"] == "r1.ghost"
    assert b["limited_by"][0]["reason_detail"] == "upstream_not_reported"


def test_a_cycle_reported_by_events_blocks_only_what_it_touches(flow: Flow) -> None:
    flow.post(
        flow.task("task_queued", "a"),
        flow.task("task_queued", "b"),
        flow.task("task_queued", "c"),
        flow.needs("a", "b"),
        flow.needs("b", "a"),
        flow.needs("c", "b"),
        flow.task("task_started", "x", "medium"),
    )
    f = flow.forecast()
    t = by_key(f)
    assert t["a"]["reason_detail"] == t["b"]["reason_detail"] == "dependency_cycle"
    assert (t["c"]["reason"], t["c"]["reason_detail"]) == ("blocked", "upstream_dependency_cycle")
    assert near(t["x"]["remaining_seconds"]["p50"], 400)
    assert f["reason_detail"] == "dependency_cycle"


def test_without_a_graph_only_running_tasks_are_forecast(flow: Flow) -> None:
    flow.post(flow.task("task_started", "a", "medium"), flow.task("task_queued", "b"))
    f = flow.forecast()
    assert (f["reason"], f["reason_detail"]) == ("unknown", "no_graph")
    assert f["remaining_seconds"]["p50"] is None and f["bottlenecks"] == []
    assert near(by_key(f)["a"]["remaining_seconds"]["p50"], 400)
    assert by_key(f)["b"]["reason_detail"] == "start_time_unknown"


def test_several_tasks_can_carry_out_one_declared_step(flow: Flow) -> None:
    flow.put(graph(step("work", "medium"), step("merge"), deps="work>merge"))
    first, second = (
        flow.task("task_started", "work", "medium"),
        flow.task("task_started", "work", "long"),
    )
    second |= {"task_id": "r1.work2"}
    flow.post(first, second, flow.task("task_queued", "merge"))
    f = flow.forecast()
    assert near(f["remaining_seconds"]["p50"], 1100)
    assert len(by_key(f)["merge"]["waiting_for"]) == 2


def test_tasks_are_matched_to_steps_by_id_when_they_carry_no_key(flow: Flow) -> None:
    flow.put(graph(step("plain", "medium")))
    where = {"workflow_id": "wf", **flow.kind("medium")}
    flow.post(ev("task_started", "plain", "r1", flow.clock.at, **where))
    [t] = flow.forecast()["tasks"]
    assert (t["task_id"], t["task_key"], t["planned"]) == ("plain", "plain", False)


def test_finished_run_and_finished_tasks(flow: Flow, db: Database) -> None:
    flow.post(
        flow.run_started(),
        flow.task("task_started", "a"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a"),
    )
    flow.clock.at += 100
    flow.post(flow.task("task_completed", "a"), flow.task("task_started", "b"))
    flow.clock.at += 100
    flow.post(flow.task("task_completed", "b"))
    f = flow.forecast()
    assert (f["reason"], f["reason_detail"]) == ("finished", "all_known_tasks_completed")
    assert offset(f, f["actual_finished_at"]) == 0 and f["forecast_id"] is None
    end = ev("run_completed", "r1.run", "r1", flow.clock.at, workflow_id="wf", status="failed")
    flow.post(flow.task("task_queued", "late"), end)
    f = flow.forecast()
    assert (f["status"], f["reason_detail"]) == ("failed", "run_failed")
    assert by_key(f)["late"]["reason_detail"] == "run_finished"
    assert flow.task_forecast("late")["remaining_seconds"]["p50"] is None
    with db.sessionmaker() as s:
        assert s.scalar(select(func.count()).select_from(WorkflowForecast)) == 0


def test_an_oversized_run_is_refused_not_guessed(flow: Flow) -> None:
    flow.post(*(flow.task("task_queued", f"t{i}") for i in range(201)), flow.needs("t1", "t0"))
    f = flow.forecast()
    assert (f["reason"], f["reason_detail"]) == ("unknown", "too_many_open_tasks")
    assert flow.task_forecast("t1")["reason_detail"] == "too_many_open_tasks"


def test_a_long_run_keeps_responses_bounded(flow: Flow) -> None:
    done = [flow.task(k, f"d{i}") for i in range(300) for k in ("task_started", "task_completed")]
    flow.post(*done, flow.task("task_started", "a", "medium"), flow.needs("b", "a"))
    f = flow.forecast()
    assert f["omitted_finished_tasks"] == 100 and len(f["tasks"]) == 202


def test_a_long_chain_of_finished_dependencies_stays_bounded(flow: Flow) -> None:
    def link(first: int, last: int) -> list[dict[str, Any]]:
        out = []
        for i in range(first, last):
            flow.clock.at += 1
            out += [
                flow.task("task_started", f"d{i:03d}"),
                flow.task("task_completed", f"d{i:03d}"),
            ]
            if i:
                out.append(flow.needs(f"d{i:03d}", f"d{i - 1:03d}"))
        return out

    flow.post(*link(0, 230), flow.task("task_started", "a", "medium"), flow.needs("a", "d229"))
    f = flow.forecast()
    assert f["omitted_finished_tasks"] == 30 and near(f["remaining_seconds"]["p50"], 400)
    listed = {t["task_id"] for t in f["tasks"]}
    assert all(e["upstream"]["task_id"] in listed for e in f["dependencies"])
    flow.post(*link(230, 233))
    kinds = {c["kind"] for c in flow.forecast()["changes"]}
    assert "task_added" in kinds and "task_removed" not in kinds


def test_a_run_without_a_graph_is_not_called_finished_between_two_tasks(flow: Flow) -> None:
    flow.post(flow.task("task_started", "a"), flow.task("task_completed", "a"))
    f = flow.forecast()
    assert (f["reason"], f["reason_detail"]) == ("unknown", "no_graph")
    assert f["actual_finished_at"] is None


# --- determinism, snapshots, tenancy -------------------------------------------------------------


def test_identical_state_gives_an_identical_forecast(flow: Flow) -> None:
    flow.put(DIAMOND)
    flow.post(flow.run_started(), flow.task("task_started", "a", "medium"))
    flow.clock.at += 37
    a, b, c = flow.forecast(), flow.forecast(), flow.forecast()
    assert len({x["forecast_id"] for x in (a, b, c)}) == 3
    same = ["tasks", "remaining_seconds", "bottlenecks", "critical_path", "seed", "support"]
    assert all(a[k] == b[k] == c[k] for k in same)
    assert b["p50_shift_seconds"] == 0


def test_get_workflow_shows_graph_states_and_the_stored_forecast(flow: Flow) -> None:
    def get(**params: Any) -> dict[str, Any]:
        r = flow.api.get("/v1/workflows/wf", params=params, headers=flow.headers)
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    flow.put({**DIAMOND, "name": "Launch flow"})
    flow.post(flow.run_started(), flow.task("task_started", "a", "medium"))
    w = get()
    assert (w["name"], w["graph"]["revision"], w["run"]["run_id"]) == ("Launch flow", 1, "r1")
    assert {t["task_key"]: t["status"] for t in w["tasks"]} == {
        "a": "running",
        "b": "pending",
        "c": "pending",
    }
    assert len(w["dependencies"]) == 2 and w["latest_forecast"] is None
    f = flow.forecast()
    stored = get()["latest_forecast"]  # has every stored quantile, not only those asked for
    assert set(stored["remaining_seconds"]) == {"p10", "p20", "p50", "p80", "p90"}
    assert only_quantiles(stored, [0.5, 0.8, 0.9]) == f
    flow.post(ev("task_started", "z", "r9", flow.clock.at + 5, workflow_id="only_events"))
    r = flow.api.get("/v1/workflows/only_events", headers=flow.headers)
    assert r.status_code == 200 and r.json()["graph"] is None


def test_snapshots_and_graph_revisions_are_immutable(flow: Flow, db: Database) -> None:
    flow.put(DIAMOND)
    flow.post(flow.run_started(), flow.task("task_started", "a", "medium"))
    f = flow.forecast()
    with db.sessionmaker() as s:
        row = s.scalars(select(WorkflowForecast)).one()
        assert row.forecast_id == f["forecast_id"]
        assert only_quantiles(row.result, [0.5, 0.8, 0.9]) == f
        assert row.inputs["tasks"]["key:a"]["state"] == ["running", 1]
        assert set(row.remaining_seconds) >= {"p10", "p20", "p50", "p80", "p90"}
    for change in (
        update(WorkflowForecast).values(reason="x"),
        update(WorkflowGraphRow).values(content_sha256="x"),
    ):
        with db.sessionmaker() as s, pytest.raises(DBAPIError, match="immutable"):
            s.execute(change)


def test_every_endpoint_is_scoped_to_the_workspace(flow: Flow, workspace: MakeWs) -> None:
    other = workspace("wk_b")
    flow.put(DIAMOND)
    flow.post(flow.run_started(), flow.task("task_started", "a", "medium"))
    for path in ("", "/graph", "/forecast", "/forecast?run_id=r1"):
        assert flow.api.get(f"/v1/workflows/wf{path}", headers=other).status_code == 404
        assert flow.api.get(f"/v1/workflows/wf{path}").status_code == 401
    assert flow.api.put("/v1/workflows/wf/graph", json=DIAMOND).status_code == 401
    assert flow.api.post("/v1/workflows", json={"name": "x"}).status_code == 401
    # The same ids in another workspace are a different workflow with its own history.
    b = Flow(flow.api, other, flow.clock)
    assert b.put(graph(step("a", "medium"))).json()["revision"] == 1
    b.post(b.run_started(), b.task("task_started", "a", "medium"))
    f = b.forecast()
    assert f["reason"] == "insufficient_history" and f["changes"][0]["kind"] == "first_forecast"
    assert len(flow.forecast()["tasks"]) == 3


def test_malformed_quantiles(flow: Flow) -> None:
    flow.put(DIAMOND)
    r = flow.api.get("/v1/workflows/wf/forecast?quantiles=2", headers=flow.headers)
    assert r.status_code == 400


def test_forecasts_of_waiting_tasks_are_scored_apart(flow: Flow) -> None:
    flow.post(
        flow.task("task_started", "a", "medium"),
        flow.task("task_queued", "b"),
        flow.needs("b", "a"),
    )
    assert flow.task_forecast("b")["remaining_seconds"]["p50"] is not None
    flow.clock.at += 400
    flow.post(flow.task("task_completed", "a", "medium"), flow.task("task_started", "b"))
    flow.clock.at += 100
    flow.post(flow.task("task_completed", "b"))
    r = flow.api.get("/v1/metrics/calibration", headers=flow.headers).json()
    target = r["target_types"]["agent_run"]
    assert target["n_scored"] == 1 and target["segments"]["status"]["pending"]["n"] == 1
    assert target["metrics"]["mae_seconds"] < 30  # 500 s of waiting and running were expected


def test_migration_0004_down_and_up(alembic_cfg: Any, db: Database) -> None:
    def state() -> tuple[set[str], set[str], set[str]]:
        i = inspect(db.engine)
        columns = [{c["name"] for c in i.get_columns(t)} for t in ("tasks", "task_dependencies")]
        return set(i.get_table_names()), columns[0], columns[1]

    command.downgrade(alembic_cfg, "0003")
    tables, tasks, deps = state()
    command.upgrade(alembic_cfg, "head")
    assert not tables & {"workflows", "workflow_graphs", "workflow_forecasts"}
    assert "task_key" not in tasks and "provenance" not in deps
    tables, tasks, deps = state()
    assert tables >= {"workflows", "workflow_graphs", "workflow_forecasts"}
    assert tasks >= {"task_key", "resource_pool"} and "provenance" in deps

"""Lists, stored forecasts over time, and forecasts shared between clients."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from conftest import T0, ev, make_client
from eta_api.db import Database
from eta_api.deps import get_now
from eta_api.main import create_app
from eta_api.models import Prediction, WorkflowForecast
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

MakeWs = Callable[[str], dict[str, str]]
KIND = {"task_type": "agent_run", "task_category": "c"}
DAY = 86_400.0


class View:
    """One workspace with history, a workflow a -> b in progress, and a movable clock."""

    def __init__(self, db: Database, client: TestClient, headers: dict[str, str]) -> None:
        self.db, self.client, self.headers, self.at = db, client, headers, DAY
        assert isinstance(client.app, FastAPI)
        client.app.dependency_overrides[get_now] = lambda: T0 + timedelta(seconds=self.at)
        events = []
        for i in range(12):
            where = {"task_id": f"h{i}", "run_id": f"h{i}", **KIND}
            events.append(ev("task_started", at=60.0 * i, **where))
            events.append(ev("task_completed", at=60.0 * i + 100 + i, **where))
        where = {"run_id": "r", "workflow_id": "wf", **KIND}
        needs = {"attributes": {"upstream_task_id": "a"}}
        events.append(ev("task_started", "a", at=DAY, **where))
        events.append(ev("task_queued", "b", at=DAY, **where))
        events.append(ev("dependency_added", "b", at=DAY, **where, **needs))
        self.post(*events)

    def post(self, *events: dict[str, Any]) -> None:
        self.call("POST", "/v1/events", json={"events": list(events)})

    def call(self, method: str, path: str, **kw: Any) -> Any:
        r = self.client.request(method, path, headers=self.headers, **kw)
        assert r.status_code == 200, r.text
        return r.json()

    def refresh(self) -> Any:
        return self.call("POST", "/v1/tasks/forecasts", json={"task_ids": ["a", "b", "h1"]})

    def stored(self) -> int:
        with self.db.sessionmaker() as s:
            return sum(
                s.scalar(select(func.count()).select_from(m)) or 0
                for m in (Prediction, WorkflowForecast)
            )


def test_watching_shares_snapshots_and_reading_makes_none(
    db: Database, client: TestClient, workspace: MakeWs
) -> None:
    v = View(db, client, workspace("wk"))
    first = v.refresh()
    assert first["computed"] == 2 and first["forecasts"].keys() == {"a", "b"}
    assert first["forecasts"]["b"]["basis"] == "workflow"
    v.at += 30
    assert v.refresh()["computed"] == 0
    path = "/v1/workflows/wf/forecast"
    one = v.call("GET", path, params={"max_age_seconds": 60})
    assert one["as_of"] == first["as_of"]
    before = v.stored()
    listed = {t["task_id"]: t for t in v.call("GET", "/v1/tasks?state=open")["items"]}
    assert listed["b"]["waiting_for"] == [{"task_id": "a", "task_key": None, "status": "running"}]
    assert listed["b"]["forecast"]["up_to_date"] and listed["a"]["forecast"]["up_to_date"]
    assert v.call("GET", "/v1/workflows")["items"][0]["forecast"]["up_to_date"]
    assert v.stored() == before == 2
    v.at += 60
    assert v.refresh()["computed"] == 2  # too old now
    v.post(ev("task_completed", "a", "r", v.at, workflow_id="wf", **KIND))
    listed = {t["task_id"]: t for t in v.call("GET", "/v1/tasks?state=open")["items"]}
    assert listed["b"]["waiting_for"] == [] and not listed["b"]["forecast"]["up_to_date"]
    assert v.call("GET", path, params={"max_age_seconds": 60})["as_of"] != one["as_of"]

    history = v.call("GET", "/v1/tasks/a/forecasts")
    assert history["actual_finished_at"] is not None
    assert {f["basis"] for f in history["items"]} == {"task", "workflow"}
    run = v.call("GET", "/v1/runs/r/forecasts")
    assert run["total"] == 3 and run["items"][0]["changes"][0]["kind"] == "first_forecast"
    spread = v.call("GET", "/v1/runs/r/forecasts?limit=2&spread=true")["items"]
    assert spread == [run["items"][0], run["items"][2]]


def test_nothing_of_another_workspace_is_listed(
    db: Database, client: TestClient, workspace: MakeWs
) -> None:
    v = View(db, client, workspace("wk_a"))
    v.refresh()
    v.headers = workspace("wk_b")
    assert v.call("GET", "/v1/tasks")["total"] == v.call("GET", "/v1/workflows")["total"] == 0
    assert v.refresh() == {**v.refresh(), "forecasts": {}, "computed": 0}
    assert not any(v.call("GET", "/v1/task-filters").values())
    for path in ("tasks/a/forecasts", "tasks/a/events", "runs/r/forecasts"):
        assert client.get(f"/v1/{path}", headers=v.headers).status_code == 404


def test_a_browser_task_with_an_unverified_end_is_not_active(
    db: Database, client: TestClient, workspace: MakeWs
) -> None:
    v = View(db, client, workspace("wk"))
    where = {"run_id": "chat", "source_type": "browser_observed", "task_type": "model_call"}
    lost = {"status": "unknown", "attributes": {"end_reason": "observation_gap"}}
    v.post(
        ev("task_started", "seen", at=DAY, **where),
        ev("task_progress", "seen", at=DAY + 20, **where, **lost),
    )
    v.at = DAY + 500
    (task,) = v.call("GET", "/v1/tasks?state=unverified")["items"]
    assert (task["status"], task["end_reason"]) == ("running", "observation_gap")
    assert "seen" not in [t["task_id"] for t in v.call("GET", "/v1/tasks?state=open")["items"]]
    f = v.call("GET", "/v1/tasks/seen/forecast")
    assert (f["reason_detail"], f["elapsed_active_seconds"]) == ("end_not_observed", 20)


def test_dashboard_files_and_headers(db: Database, tmp_path: Path) -> None:
    (tmp_path / "secret").write_text("no")
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text("<!doctype html>page")
    (build / "assets" / "a.js").write_text("1")
    from eta_api.config import Settings

    settings = Settings(database_url=db.url, dashboard_dir=build)
    with TestClient(create_app(settings, db)) as c:
        page = c.get("/dashboard/workflows/any.id")
        assert page.text == "<!doctype html>page"
        assert "script-src 'self'" in page.headers["content-security-policy"]
        assert "immutable" in c.get("/dashboard/assets/a.js").headers["cache-control"]
        for path in ("missing.js", "%2e%2e/%2e%2e/secret", "..%2f..%2fsecret"):
            assert c.get(f"/dashboard/assets/{path}").status_code == 404
        assert c.get("/v1/runs").headers["cache-control"] == "no-store"


def test_local_mode_refuses_foreign_host_names(db: Database) -> None:
    with make_client(db, auth_mode="local") as c:
        assert c.get("/v1/session").json()["workspace_id"] == "wk_local"
        assert c.get("/v1/session", headers={"Host": "evil.example"}).status_code == 403

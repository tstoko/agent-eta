"""Declaring a workflow's graph and pool capacities (``PUT /v1/workflows/{id}/graph``).

Building a graph only collects plain values. Sending it never raises because of the backend; the
server checks the graph and :class:`WorkflowDeclaration` carries its answer.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Unpack
from urllib.parse import quote

from universal_eta._events import (
    COMPLEXITY_BUCKETS,
    SOURCE_NAME,
    TASK_TYPES,
    count,
    exact_text,
    label_text,
    slug,
)
from universal_eta._forecast import exchange
from universal_eta._transport import Http

if TYPE_CHECKING:
    from universal_eta._client import TaskOptions


@dataclass(frozen=True)
class WorkflowDeclaration:
    """Whether the server has the graph now.

    ``reason`` is ``None`` on success. Otherwise: ``cycle``, ``invalid_graph``, ``disabled``,
    ``invalid_workflow_id``, ``unreachable``, ``timeout``, ``endpoint_not_found``,
    ``http_<status>`` or ``invalid_response``. ``detail`` is the server's explanation.
    """

    workflow_id: str | None
    revision: int | None = None
    #: False when the server already had exactly this graph.
    changed: bool = False
    reason: str | None = None
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None


class WorkflowGraph:
    """The steps every run of a workflow goes through.

    A step is matched with the task of the same name (or ``key``) in a run::

        graph = WorkflowGraph()
        graph.task("research", agent="a1")
        graph.task("write", agent="a2", depends_on=["research"])
        graph.pool("llm", capacity=2)
        eta.declare_workflow("launch-flow", graph)
    """

    def __init__(self) -> None:
        self._tasks: list[dict[str, Any]] = []
        self._dependencies: dict[tuple[str, str], None] = {}
        self._pools: dict[str, Any] = {}

    def task(self, name: str, **options: Unpack[TaskOptions]) -> str:
        """Add a step; same options as :meth:`Run.task`, with ``depends_on`` naming other
        steps. Returns its key. Describe a step as its task will be described: comparable past
        tasks are found by that."""
        from universal_eta._client import check_options

        check_options(options)
        label = label_text(name, 1000) or "task"
        key = slug(options.get("key")) or slug(label) or "task"
        task_type = options.get("task_type", "user_defined")
        complexity = options.get("complexity")
        step = {
            "key": key,
            "agent_id": slug(options.get("agent")),
            "task_type": task_type if task_type in TASK_TYPES else "user_defined",
            "task_category": label_text(options.get("category") or label, 100),
            "source_type": "sdk_instrumented",
            "source_name": SOURCE_NAME,
            "provider": exact_text(options.get("provider"), 100),
            "model_id": exact_text(options.get("model"), 200),
            "resource_pool": exact_text(options.get("pool"), 200),
            "input_tokens": count(options.get("input_tokens")),
            "input_bytes": count(options.get("input_bytes")),
            "complexity_bucket": complexity if complexity in COMPLEXITY_BUCKETS else None,
        }
        self._tasks.append({k: v for k, v in step.items() if v is not None})
        upstream = options.get("depends_on")
        if upstream is None:
            names: list[Any] = []
        elif isinstance(upstream, str) or not isinstance(upstream, Iterable):
            names = [upstream]
        else:
            names = list(upstream)
        for item in names:
            # An unusable name is sent as it is, so that the server names it instead of the
            # dependency silently going missing.
            self._dependencies[slug(item) or str(item), key] = None
        return key

    def pool(self, name: str, capacity: int) -> None:
        """At most ``capacity`` tasks with ``pool=name`` run at the same time."""
        self._pools[name] = capacity

    def _body(self, name: str) -> bytes:
        return json.dumps(
            {
                "name": label_text(name, 200),
                "tasks": self._tasks,
                "dependencies": [{"upstream": u, "downstream": d} for u, d in self._dependencies],
                "pools": [{"name": n, "capacity": c} for n, c in self._pools.items()],
            }
        ).encode()


def declare(
    http: Http, workflow_id: str | None, name: str, graph: WorkflowGraph
) -> WorkflowDeclaration:
    def failed(reason: str, detail: str | None = None) -> WorkflowDeclaration:
        return WorkflowDeclaration(workflow_id, reason=reason, detail=detail)

    if workflow_id is None:
        return failed("invalid_workflow_id")
    try:
        body = graph._body(name)
    except Exception as exc:  # e.g. a capacity that cannot be written as JSON
        return failed("invalid_graph", type(exc).__name__)
    # The program is the authority on its own graph, whatever revision the server has.
    path = f"/v1/workflows/{quote(workflow_id, safe='')}/graph"
    reason, data = exchange(http, "PUT", path, body, {"If-Match": "*"})
    detail = data.get("detail")
    if reason is not None:
        message = detail.get("message") if isinstance(detail, dict) else None
        if reason == "http_409" and isinstance(detail, dict) and "cycle" in detail:
            reason = "cycle"
        elif reason == "http_422":
            reason, message = "invalid_graph", message or _first_problem(detail)
        return failed(reason, message if isinstance(message, str) else None)
    revision = data.get("revision")
    if not isinstance(revision, int):
        return failed("invalid_response")
    return WorkflowDeclaration(workflow_id, revision, data.get("changed") is True)


def _first_problem(detail: Any) -> str | None:
    """FastAPI lists schema violations as ``[{"loc": [...], "msg": ...}]``."""
    try:
        return f"{'.'.join(map(str, detail[0]['loc'][1:]))}: {detail[0]['msg']}"
    except (LookupError, TypeError):
        return None

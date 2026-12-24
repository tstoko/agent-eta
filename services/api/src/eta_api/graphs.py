"""Declared workflow graphs: input model, validation and revisions.

A declared graph is a *template*. It names the steps of a workflow by ``key``, which stays the
same in every run, while task ids are unique per run. ``eta_api.workflows`` applies the template
to the tasks of one run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from eta_schemas import Identifier, SourceType, TaskType
from eta_workflow import GraphIssue, check_graph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_api.changes import record_change
from eta_api.db import utcnow
from eta_api.ingest import insert_into
from eta_api.models import Workflow, WorkflowGraphRow

#: Largest graph accepted, and most open tasks simulated in one forecast.
MAX_TASKS = 200
MAX_DEPENDENCIES = 5_000

PoolName = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Label = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class GraphTask(BaseModel):
    """One step. Everything but ``key`` is optional; it describes the step before it is reported,
    so that similar past tasks can be found. Unknown values stay null."""

    model_config = ConfigDict(extra="forbid")

    key: Identifier
    agent_id: Identifier | None = None
    task_type: TaskType | None = None
    task_category: Label | None = None
    #: How the step will be reported. Without it no history counts as comparable.
    source_type: SourceType | None = None
    source_name: Label | None = None
    provider: Label | None = None
    model_id: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    resource_pool: PoolName | None = None
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    input_bytes: Annotated[int, Field(ge=0)] | None = None
    tool_name: PoolName | None = None
    complexity_bucket: Literal["small", "medium", "large", "xlarge"] | None = None


class GraphDependency(BaseModel):
    """``downstream`` may start only after ``upstream`` has finished."""

    model_config = ConfigDict(extra="forbid")

    upstream: Identifier
    downstream: Identifier


class GraphPool(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PoolName
    #: How many tasks of the pool can run at the same time.
    capacity: Annotated[int, Field(ge=1, le=100_000)]


class WorkflowGraphIn(BaseModel):
    """The complete graph; it replaces the previous revision. A graph with pools but no tasks
    only declares capacities."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    tasks: Annotated[list[GraphTask], Field(max_length=MAX_TASKS)] = []
    dependencies: Annotated[list[GraphDependency], Field(max_length=MAX_DEPENDENCIES)] = []
    pools: Annotated[list[GraphPool], Field(max_length=MAX_TASKS)] = []

    @model_validator(mode="after")
    def _pools_are_unique(self) -> WorkflowGraphIn:
        if len({p.name for p in self.pools}) < len(self.pools):
            raise ValueError("a pool is declared more than once")
        return self

    def definition(self) -> dict[str, Any]:
        """Canonical content: independent of the order in which things were listed."""
        return {
            "tasks": sorted(
                (t.model_dump(mode="json") for t in self.tasks), key=lambda t: str(t["key"])
            ),
            "dependencies": sorted(
                (d.model_dump() for d in self.dependencies),
                key=lambda d: (d["upstream"], d["downstream"]),
            ),
            "pools": sorted((p.model_dump() for p in self.pools), key=lambda p: str(p["name"])),
        }


class InvalidGraphError(Exception):
    def __init__(self, issues: list[GraphIssue]) -> None:
        super().__init__("; ".join(i.message for i in issues))
        self.issues = issues

    @property
    def cycle(self) -> tuple[str, ...] | None:
        return next((i.task_ids for i in self.issues if i.kind == "cycle"), None)


class StaleRevisionError(Exception):
    def __init__(self, message: str, current: int) -> None:
        super().__init__(message)
        self.current = current


@dataclass(frozen=True)
class Graph:
    """The current revision of a workflow's declared graph."""

    workflow_id: str
    name: str
    revision: int
    definition: dict[str, Any]
    created_at: Any = None
    #: Change number of the workflow's declaration.
    change_seq: int = 0


def validate(graph: WorkflowGraphIn) -> None:
    issues = check_graph(
        [t.key for t in graph.tasks], [(d.upstream, d.downstream) for d in graph.dependencies]
    )
    if issues:
        raise InvalidGraphError(issues)


def load_graph(session: Session, workspace_id: str, workflow_id: str | None) -> Graph | None:
    """The current graph; ``None`` if the workflow was never declared."""
    if workflow_id is None:
        return None
    found = session.execute(
        select(Workflow, WorkflowGraphRow)
        .outerjoin(
            WorkflowGraphRow,
            (WorkflowGraphRow.workspace_id == Workflow.workspace_id)
            & (WorkflowGraphRow.workflow_id == Workflow.workflow_id)
            & (WorkflowGraphRow.revision == Workflow.revision),
        )
        .where(Workflow.workspace_id == workspace_id, Workflow.workflow_id == workflow_id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if found is None:
        return None
    workflow, row = found
    empty: dict[str, Any] = {"tasks": [], "dependencies": [], "pools": []}
    return Graph(
        workflow_id,
        workflow.name,
        workflow.revision,
        empty if row is None else row.definition,
        None if row is None else row.created_at,
        workflow.change_seq,
    )


def create_workflow(session: Session, workspace_id: str, workflow_id: str, name: str) -> bool:
    """False if it already exists."""
    created = session.scalar(
        insert_into(session, Workflow)
        .values(workspace_id=workspace_id, workflow_id=workflow_id, name=name, revision=0)
        .on_conflict_do_nothing()
        .returning(Workflow.workflow_id)
    )
    if created is not None:
        record_change(session, workspace_id, workflow_ids=[workflow_id])
    session.commit()
    return created is not None


def put_graph(
    session: Session,
    workspace_id: str,
    workflow_id: str,
    graph: WorkflowGraphIn,
    if_match: str | None,
) -> tuple[Graph, bool]:
    """Store a new revision unless the content is unchanged. Returns ``(current, changed)``.

    ``if_match`` is the revision the caller has seen, or ``*`` to replace whatever is there.
    Without it only a first graph, or one identical to the current, is accepted.
    """
    validate(graph)
    definition = graph.definition()
    digest = hashlib.sha256(
        json.dumps(definition, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    session.execute(
        insert_into(session, Workflow)
        .values(
            workspace_id=workspace_id,
            workflow_id=workflow_id,
            name=graph.name or workflow_id,
            revision=0,
        )
        .on_conflict_do_nothing()
    )
    # Locked before the revision is read, so that of two writers the second sees the first.
    workflow = session.scalars(
        select(Workflow)
        .where(Workflow.workspace_id == workspace_id, Workflow.workflow_id == workflow_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()
    current = workflow.revision
    if if_match is not None and if_match != "*" and if_match != str(current):
        raise StaleRevisionError(
            f"graph revision {if_match!r} is not the current revision {current}", current
        )
    row = session.get(WorkflowGraphRow, (workspace_id, workflow_id, current))
    same = row is not None and row.content_sha256 == digest
    if not same and current > 0 and if_match is None:
        raise StaleRevisionError(
            f"the graph already exists at revision {current}; send it as If-Match to replace it",
            current,
        )
    now = utcnow()
    renamed = graph.name is not None and graph.name != workflow.name
    if graph.name is not None and renamed:
        workflow.name, workflow.updated_at = graph.name, now
    if not same:
        workflow.revision, workflow.updated_at = current + 1, now
        row = WorkflowGraphRow(
            workspace_id=workspace_id,
            workflow_id=workflow_id,
            revision=current + 1,
            content_sha256=digest,
            definition=definition,
            created_at=now,
        )
        session.flush()
        session.add(row)
    assert row is not None
    result = Graph(workflow_id, workflow.name, workflow.revision, row.definition, row.created_at)
    if renamed or not same:
        session.flush()
        record_change(session, workspace_id, workflow_ids=[workflow_id])
    session.commit()
    return result, not same

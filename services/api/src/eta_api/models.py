"""SQLAlchemy ORM models. Schema changes go through Alembic migrations only."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from eta_api.db import UTCDateTime, utcnow

JSONType = JSON().with_variant(JSONB(), "postgresql")
BigId = BigInteger().with_variant(Integer(), "sqlite")


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: Number of the last committed change in this workspace, see ``eta_api.changes``.
    change_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    #: Change number of the last deletion. What is gone cannot be named, so whoever has seen less
    #: loads everything again, and no older forecast is handed out a second time.
    deletion_seq: Mapped[int] = mapped_column(BigInteger, default=0)


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    #: sha256 of the secret. Plain keys are shown once at creation and never stored.
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    #: Space-separated names of what the key may do, see ``eta_api.auth.Scope``.
    scopes: Mapped[str] = mapped_column(String(64), default="ingest read")
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    #: Start of the hour in which the key was last used; deliberately no finer.
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


# --- M6: retention, permission and erasure ------------------------------------------------------


class RetentionSettings(Base):
    """How long a workspace keeps its data. No row, or null: until somebody deletes it."""

    __tablename__ = "retention_settings"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    #: Runs with their events, tasks and forecasts, counted from the last event received.
    run_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Forecast snapshots, counted from when they were made.
    forecast_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class TrainingPermission(Base):
    """Append-only decisions about using a workspace's data outside of it. The last one counts;
    without one the answer is no."""

    __tablename__ = "training_permissions"
    __table_args__ = (Index("ix_training_permissions_ws", "workspace_id", "id"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    allowed: Mapped[bool] = mapped_column(Boolean)
    #: Which text was agreed to.
    statement_version: Mapped[str] = mapped_column(String(32))
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: ``api`` or ``cli``.
    recorded_via: Mapped[str] = mapped_column(String(16))


class DeletedRun(Base):
    """A run that somebody deleted. Its events are not accepted again. Only a digest is kept,
    because run ids can be names that people chose."""

    __tablename__ = "deleted_runs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    run_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class MaintenanceLease(Base):
    """Which server process does a periodic job at the moment, and when it was last done."""

    __tablename__ = "maintenance_leases"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    leased_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Event(Base):
    """Immutable event log; the original validated event is preserved for audit."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("workspace_id", "event_id", name="uq_events_workspace_event"),
        Index("ix_events_ws_task", "workspace_id", "task_id"),
        Index("ix_events_ws_run", "workspace_id", "run_id"),
        Index("ix_events_ws_occurred", "workspace_id", "occurred_at"),
        Index("ix_events_ws_workflow", "workspace_id", "workflow_id"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    event_id: Mapped[str] = mapped_column(String(128))
    schema_version: Mapped[str] = mapped_column(String(16))
    run_id: Mapped[str] = mapped_column(String(128))
    task_id: Mapped[str] = mapped_column(String(128))
    workflow_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32))
    source_type: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime())
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_ws_last_event", "workspace_id", "last_event_at"),
        Index("ix_runs_ws_workflow", "workspace_id", "workflow_id"),
        Index("ix_runs_ws_change", "workspace_id", "change_seq"),
        Index("ix_runs_ws_updated", "workspace_id", "updated_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    run_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workflow_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    #: When the last event was received, by the server's clock. Retention counts from here.
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: The workspace's change number when this run last changed.
    change_seq: Mapped[int] = mapped_column(BigInteger, default=0)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "run_id"], ["runs.workspace_id", "runs.run_id"], ondelete="CASCADE"
        ),
        Index("ix_tasks_ws_run", "workspace_id", "run_id"),
        Index("ix_tasks_ws_workflow", "workspace_id", "workflow_id"),
        Index("ix_tasks_ws_type_last", "workspace_id", "task_type", "last_event_at"),
        Index("ix_tasks_ws_last_event", "workspace_id", "last_event_at"),
        Index("ix_tasks_ws_change", "workspace_id", "change_seq"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(128))
    workflow_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    parent_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    queued_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    first_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    task_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    anomalies: Mapped[list[str]] = mapped_column(JSONType, default=list)
    #: Derived by the reducer for the current attempt (see ``TaskState``).
    active_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    waiting_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    blocked_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_since: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    idle_since: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    start_features: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    #: Step of the workflow's declared graph this task carries out, and the pool it runs in.
    task_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resource_pool: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: Set while the last thing reported is that the end could not be verified. Such a task stays
    #: open, but nothing says that it is still running.
    end_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    #: ``None`` for rows written before timing was derived; ``eta-api migrate`` rebuilds them.
    timing_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    change_seq: Mapped[int] = mapped_column(BigInteger, default=0)


class TaskDependency(Base):
    """Finish-to-start edge: ``downstream`` may start only after ``upstream`` finishes."""

    __tablename__ = "task_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "downstream_task_id"],
            ["tasks.workspace_id", "tasks.task_id"],
            ondelete="CASCADE",
        ),
        Index("ix_deps_ws_run", "workspace_id", "run_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    downstream_task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    upstream_task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(128))
    #: ``declared``, ``framework_trace`` or ``inferred_low_confidence``. Only declared edges
    #: constrain a schedule.
    provenance: Mapped[str] = mapped_column(String(32), default="declared")


class Prediction(Base):
    """Immutable forecast snapshot; database triggers reject updates.

    The realised outcome is not copied here. It is joined from ``tasks`` on
    ``(workspace_id, task_id)`` and only counts when ``attempt`` still matches.
    """

    __tablename__ = "predictions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "task_id"], ["tasks.workspace_id", "tasks.task_id"], ondelete="CASCADE"
        ),
        Index("ix_predictions_ws_task", "workspace_id", "task_id", "attempt"),
        Index("ix_predictions_ws_task_time", "workspace_id", "task_id", "generated_at"),
        Index("ix_predictions_ws_type_time", "workspace_id", "target_type", "generated_at"),
        Index("ix_predictions_ws_time", "workspace_id", "generated_at"),
    )

    prediction_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    task_id: Mapped[str] = mapped_column(String(128))
    attempt: Mapped[int] = mapped_column(Integer)
    generated_at: Mapped[datetime] = mapped_column(UTCDateTime())
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    task_category: Mapped[str | None] = mapped_column(String(200), nullable=True)
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    elapsed_active_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    waiting_seconds: Mapped[float] = mapped_column(Float)
    blocked_seconds: Mapped[float] = mapped_column(Float)
    #: ``pNN`` -> seconds until finish, or null. Always includes p10, p20, p50, p80 and p90.
    remaining_seconds: Mapped[dict[str, float | None]] = mapped_column(JSONType)
    #: Seconds until execution (re)starts, when the workflow graph determines it.
    start_seconds: Mapped[dict[str, float | None] | None] = mapped_column(JSONType, nullable=True)
    #: Unfinished upstream tasks at the time and their expected windows.
    waiting_for: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    active_remaining_seconds: Mapped[dict[str, float | None]] = mapped_column(JSONType)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason_detail: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: Tasks that quantiles are null because of, in a workflow-based forecast.
    limited_by: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    confidence_label: Mapped[str] = mapped_column(String(32))
    confidence_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    assumptions: Mapped[list[str] | None] = mapped_column(JSONType, nullable=True)
    effective_sample_size: Mapped[float] = mapped_column(Float)
    cohort: Mapped[dict[str, Any]] = mapped_column(JSONType)
    features: Mapped[dict[str, Any]] = mapped_column(JSONType)
    config: Mapped[dict[str, Any]] = mapped_column(JSONType)
    history_scope: Mapped[str] = mapped_column(String(32))
    method: Mapped[str] = mapped_column(String(64))
    predictor_version: Mapped[str] = mapped_column(String(32))
    #: The workspace's change number when this was computed.
    state_seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# --- M3: workflows ----------------------------------------------------------------------------


class Workflow(Base):
    """A named workflow with a declared graph. Workflows only seen in events have no row."""

    __tablename__ = "workflows"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    workflow_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    #: Current graph revision; 0 while no graph has been declared.
    revision: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    change_seq: Mapped[int] = mapped_column(BigInteger, default=0)


class WorkflowGraphRow(Base):
    """One immutable revision of a declared graph."""

    __tablename__ = "workflow_graphs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "workflow_id"],
            ["workflows.workspace_id", "workflows.workflow_id"],
            ondelete="CASCADE",
        ),
    )

    workspace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class WorkflowForecast(Base):
    """Immutable workflow forecast snapshot; database triggers reject updates."""

    __tablename__ = "workflow_forecasts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "run_id"], ["runs.workspace_id", "runs.run_id"], ondelete="CASCADE"
        ),
        Index("ix_workflow_forecasts_ws_run", "workspace_id", "run_id", "id"),
        Index("ix_workflow_forecasts_ws_time", "workspace_id", "generated_at"),
    )

    #: Storage order. Times of simultaneous requests can tie or be out of order.
    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    forecast_id: Mapped[str] = mapped_column(String(36), unique=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    workflow_id: Mapped[str] = mapped_column(String(128))
    run_id: Mapped[str] = mapped_column(String(128))
    generated_at: Mapped[datetime] = mapped_column(UTCDateTime())
    graph_revision: Mapped[int] = mapped_column(Integer)
    previous_forecast_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: ``pNN`` -> seconds until the workflow completes, or null.
    remaining_seconds: Mapped[dict[str, float | None]] = mapped_column(JSONType)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason_detail: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: What the forecast was computed from, per task; compared to explain the next change.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONType)
    #: The complete response, including every task and every stored quantile.
    result: Mapped[dict[str, Any]] = mapped_column(JSONType)
    simulator_version: Mapped[str] = mapped_column(String(32))
    predictor_version: Mapped[str] = mapped_column(String(32))
    #: The workspace's change number when this was computed.
    state_seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# --- M1.5: public trace sourcing, provenance and evaluation ---------------------------------
# Public-dataset records live in their own namespace and never reference workspace event tables.


class DataSourceRow(Base):
    """Snapshot of a catalogue entry as synced into the database."""

    __tablename__ = "data_sources"

    source_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    licence: Mapped[str] = mapped_column(String(80))
    rights_status: Mapped[str] = mapped_column(String(32))
    approved_uses: Mapped[list[str]] = mapped_column(JSONType, default=list)
    rights_digest: Mapped[str] = mapped_column(String(64))
    catalogue_version: Mapped[int] = mapped_column(Integer)
    entry: Mapped[dict[str, Any]] = mapped_column(JSONType)
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: The rights decision that was withdrawn here. It stays withdrawn, whatever the catalogue
    #: says, until the catalogue has a new review and with it another digest.
    withdrawn_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    withdrawn_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class DatasetRights(Base):
    """Append-only history of rights decisions (one row per distinct decision)."""

    __tablename__ = "dataset_rights"
    __table_args__ = (UniqueConstraint("source_id", "rights_digest", name="uq_rights_decision"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.source_id"))
    rights_status: Mapped[str] = mapped_column(String(32))
    approved_uses: Mapped[list[str]] = mapped_column(JSONType, default=list)
    reviewed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rights_digest: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class ImportBatch(Base):
    __tablename__ = "import_batches"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.source_id"), index=True)
    artifact_id: Mapped[str] = mapped_column(String(200))
    source_revision: Mapped[str] = mapped_column(String(200))
    #: sha256 of the file actually read (pinned artifact or committed fixture).
    input_sha256: Mapped[str] = mapped_column(String(64))
    #: sha256 of the upstream pinned artifact the input derives from.
    upstream_sha256: Mapped[str] = mapped_column(String(64))
    input_kind: Mapped[str] = mapped_column(String(32))  # pinned_artifact | fixture
    parser_id: Mapped[str] = mapped_column(String(80))
    parser_version: Mapped[str] = mapped_column(String(32))
    extraction_mode: Mapped[str] = mapped_column(String(32), default="metadata_only")
    rights_digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="running")
    lines_committed: Mapped[int] = mapped_column(BigInteger, default=0)
    rows_read: Mapped[int] = mapped_column(BigInteger, default=0)
    records_accepted: Mapped[int] = mapped_column(BigInteger, default=0)
    records_duplicate: Mapped[int] = mapped_column(BigInteger, default=0)
    records_quarantined: Mapped[int] = mapped_column(BigInteger, default=0)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    manifest: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)


class ImportError_(Base):
    """Quarantined items: reason code and hashed reference only, never raw content."""

    __tablename__ = "import_errors"
    __table_args__ = (
        UniqueConstraint("batch_id", "line_no", "reason", "ref", name="uq_import_error"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.batch_id"), index=True)
    line_no: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(80))
    ref: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class DatasetRecord(Base):
    __tablename__ = "dataset_records"
    __table_args__ = (
        Index("ix_records_src_target_time", "source_id", "target_type", "reference_time"),
        Index("ix_records_group", "group_key"),
        Index("ix_records_batch", "import_batch_id"),
        Index("ix_records_ns", "namespace", "workspace_id"),
        Index("ix_records_target_start", "target_type", "started_at"),
    )

    #: sha256(source_id | source_revision | record_key): stable across replays.
    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: "public" for public datasets; tenant data would use "workspace" + workspace_id.
    namespace: Mapped[str] = mapped_column(String(16), default="public")
    workspace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.source_id"))
    source_revision: Mapped[str] = mapped_column(String(200))
    import_batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.batch_id"))
    transform_version: Mapped[str] = mapped_column(String(80))
    schema_version: Mapped[str] = mapped_column(String(32))
    record_key: Mapped[str] = mapped_column(String(200))
    parent_record_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    group_key: Mapped[str] = mapped_column(String(64))
    actor_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_type: Mapped[str] = mapped_column(String(32))
    time_semantics: Mapped[str] = mapped_column(String(80))
    reference_time: Mapped[datetime] = mapped_column(UTCDateTime())
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp_quality: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(16))
    completion_verification: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str | None] = mapped_column(String(80), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    harness: Mapped[str | None] = mapped_column(String(80), nullable=True)
    task_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    features: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    post_hoc: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    missing: Mapped[dict[str, str]] = mapped_column(JSONType, default=dict)
    quality_flags: Mapped[list[str]] = mapped_column(JSONType, default=list)
    data_rights_scope: Mapped[list[str]] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class DataQualityReport(Base):
    __tablename__ = "data_quality_reports"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.batch_id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    report: Mapped[dict[str, Any]] = mapped_column(JSONType)


class TrainingSnapshot(Base):
    """Immutable, content-addressed cohort of rights-eligible records."""

    __tablename__ = "training_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    definition: Mapped[dict[str, Any]] = mapped_column(JSONType)
    card: Mapped[dict[str, Any]] = mapped_column(JSONType)
    record_count: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: Set when something it contains may no longer be used. It is kept as a record only.
    invalidated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    invalidated_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class TrainingSnapshotRecord(Base):
    __tablename__ = "training_snapshot_records"

    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("training_snapshots.snapshot_id", ondelete="CASCADE"), primary_key=True
    )
    record_id: Mapped[str] = mapped_column(
        ForeignKey("dataset_records.record_id", ondelete="CASCADE"), primary_key=True
    )


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("training_snapshots.snapshot_id"))
    evaluator_version: Mapped[str] = mapped_column(String(32))
    config: Mapped[dict[str, Any]] = mapped_column(JSONType)
    results: Mapped[dict[str, Any]] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    #: Set when something it contains may no longer be used. It is kept as a record only.
    invalidated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    invalidated_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

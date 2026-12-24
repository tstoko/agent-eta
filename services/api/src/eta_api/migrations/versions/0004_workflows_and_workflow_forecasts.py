"""workflow graphs, workflow forecast snapshots, task keys and edge provenance

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
STAMP = sa.DateTime(timezone=True)

# Plain ADD/DROP COLUMN on purpose, as in 0003. ``eta-api migrate`` fills the task columns of
# stored tasks from their events afterwards (the reducer's TIMING_VERSION changed).
COLUMNS = (
    ("tasks", "task_key", sa.String(128), None),
    ("tasks", "resource_pool", sa.String(200), None),
    ("task_dependencies", "provenance", sa.String(32), "declared"),
    ("predictions", "start_seconds", JSON, None),
    ("predictions", "waiting_for", JSON, None),
)
#: Rows may be deleted (retention, erasure) but never rewritten.
IMMUTABLE = ("workflow_graphs", "workflow_forecasts")


def upgrade() -> None:
    for table, name, kind, default in COLUMNS:
        op.add_column(
            table, sa.Column(name, kind, nullable=default is None, server_default=default)
        )
    op.create_table(
        "workflows",
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("workflow_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", STAMP, nullable=False),
        sa.Column("updated_at", STAMP, nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("workspace_id", "workflow_id"),
    )
    op.create_table(
        "workflow_graphs",
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("workflow_id", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("definition", JSON, nullable=False),
        sa.Column("created_at", STAMP, nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "workflow_id"],
            ["workflows.workspace_id", "workflows.workflow_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "workflow_id", "revision"),
    )
    op.create_table(
        "workflow_forecasts",
        sa.Column("id", BIG_ID, autoincrement=True, nullable=False),
        sa.Column("forecast_id", sa.String(36), nullable=False),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("workflow_id", sa.String(128), nullable=False),
        sa.Column("run_id", sa.String(128), nullable=False),
        sa.Column("generated_at", STAMP, nullable=False),
        sa.Column("graph_revision", sa.Integer(), nullable=False),
        sa.Column("previous_forecast_id", sa.String(36), nullable=True),
        sa.Column("remaining_seconds", JSON, nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("reason_detail", sa.String(80), nullable=True),
        sa.Column("inputs", JSON, nullable=False),
        sa.Column("result", JSON, nullable=False),
        sa.Column("simulator_version", sa.String(32), nullable=False),
        sa.Column("predictor_version", sa.String(32), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["runs.workspace_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("forecast_id", name="uq_workflow_forecasts_forecast"),
    )
    op.create_index(
        "ix_workflow_forecasts_ws_run",
        "workflow_forecasts",
        ["workspace_id", "run_id", "id"],
    )
    op.create_index("ix_runs_ws_workflow", "runs", ["workspace_id", "workflow_id"])
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute(
            "CREATE FUNCTION reject_row_update() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION '% are immutable', TG_TABLE_NAME; END $$"
        )
    for table in IMMUTABLE:
        action = (
            "FOR EACH ROW EXECUTE FUNCTION reject_row_update()"
            if postgres
            else f"BEGIN SELECT RAISE(ABORT, '{table} are immutable'); END"
        )
        op.execute(f"CREATE TRIGGER {table}_immutable BEFORE UPDATE ON {table} {action}")


def downgrade() -> None:
    op.drop_index("ix_runs_ws_workflow", table_name="runs")
    for table in ("workflow_forecasts", "workflow_graphs", "workflows"):
        op.drop_table(table)  # drops its triggers and indexes
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION reject_row_update()")
    for table, name, _, _ in reversed(COLUMNS):
        op.drop_column(table, name)

"""task timing and immutable prediction snapshots

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
STAMP = sa.DateTime(timezone=True)

# Plain ADD/DROP COLUMN on purpose: batch mode rebuilds ``tasks`` on SQLite, and dropping the old
# copy would cascade into its child tables.
TASK_COLUMNS = (
    ("active_seconds", sa.Float()),
    ("waiting_seconds", sa.Float()),
    ("blocked_seconds", sa.Float()),
    ("active_since", STAMP),
    ("idle_since", STAMP),
    ("start_features", JSON),
    ("timing_version", sa.Integer()),
)


def upgrade() -> None:
    for name, kind in TASK_COLUMNS:
        op.add_column("tasks", sa.Column(name, kind, nullable=True))
    op.create_index(
        "ix_tasks_ws_type_last", "tasks", ["workspace_id", "task_type", "last_event_at"]
    )
    op.create_table(
        "predictions",
        sa.Column("prediction_id", sa.String(36), nullable=False),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("generated_at", STAMP, nullable=False),
        sa.Column("target_type", sa.String(32), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=True),
        sa.Column("task_category", sa.String(200), nullable=True),
        sa.Column("provider", sa.String(100), nullable=True),
        sa.Column("model_id", sa.String(200), nullable=True),
        sa.Column("elapsed_active_seconds", sa.Float(), nullable=True),
        sa.Column("waiting_seconds", sa.Float(), nullable=False),
        sa.Column("blocked_seconds", sa.Float(), nullable=False),
        sa.Column("remaining_seconds", JSON, nullable=False),
        sa.Column("active_remaining_seconds", JSON, nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("reason_detail", sa.String(80), nullable=True),
        sa.Column("confidence_label", sa.String(32), nullable=False),
        sa.Column("effective_sample_size", sa.Float(), nullable=False),
        sa.Column("cohort", JSON, nullable=False),
        sa.Column("features", JSON, nullable=False),
        sa.Column("config", JSON, nullable=False),
        sa.Column("history_scope", sa.String(32), nullable=False),
        sa.Column("method", sa.String(64), nullable=False),
        sa.Column("predictor_version", sa.String(32), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "task_id"],
            ["tasks.workspace_id", "tasks.task_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("prediction_id"),
    )
    op.create_index("ix_predictions_ws_task", "predictions", ["workspace_id", "task_id", "attempt"])
    op.create_index(
        "ix_predictions_ws_type_time",
        "predictions",
        ["workspace_id", "target_type", "generated_at"],
    )
    # Snapshots may be deleted (retention, erasure) but never rewritten.
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION predictions_reject_update() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'predictions are immutable'; END $$"
        )
        op.execute(
            "CREATE TRIGGER predictions_immutable BEFORE UPDATE ON predictions "
            "FOR EACH ROW EXECUTE FUNCTION predictions_reject_update()"
        )
    else:
        op.execute(
            "CREATE TRIGGER predictions_immutable BEFORE UPDATE ON predictions "
            "BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END"
        )


def downgrade() -> None:
    op.drop_table("predictions")  # drops its trigger and indexes
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION predictions_reject_update()")
    op.drop_index("ix_tasks_ws_type_last", table_name="tasks")
    for name, _ in reversed(TASK_COLUMNS):
        op.drop_column("tasks", name)

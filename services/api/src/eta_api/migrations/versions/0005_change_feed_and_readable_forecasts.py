"""change numbers for the live stream, unverified endings, self-contained forecast snapshots

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

# Plain ADD/DROP COLUMN on purpose, as in 0003: it keeps the triggers that make snapshots
# immutable. ``eta-api migrate`` fills ``tasks.end_reason`` of stored tasks from their events
# afterwards (the reducer's TIMING_VERSION changed).
COLUMNS = (
    ("workspaces", "change_seq", sa.BigInteger(), "0"),
    ("runs", "change_seq", sa.BigInteger(), "0"),
    ("tasks", "change_seq", sa.BigInteger(), "0"),
    ("workflows", "change_seq", sa.BigInteger(), "0"),
    ("tasks", "end_reason", sa.String(100), None),
    ("predictions", "state_seq", sa.BigInteger(), None),
    ("predictions", "confidence_reason", sa.Text(), None),
    ("predictions", "assumptions", JSON, None),
    ("predictions", "limited_by", JSON, None),
    ("workflow_forecasts", "state_seq", sa.BigInteger(), None),
)
INDEXES = (
    ("ix_runs_ws_change", "runs", ["workspace_id", "change_seq"]),
    ("ix_tasks_ws_change", "tasks", ["workspace_id", "change_seq"]),
    ("ix_tasks_ws_last_event", "tasks", ["workspace_id", "last_event_at"]),
    ("ix_predictions_ws_task_time", "predictions", ["workspace_id", "task_id", "generated_at"]),
)


def upgrade() -> None:
    for table, name, kind, default in COLUMNS:
        op.add_column(
            table, sa.Column(name, kind, nullable=default is None, server_default=default)
        )
    for index, table, columns in INDEXES:
        op.create_index(index, table, columns)


def downgrade() -> None:
    for index, table, _ in INDEXES:
        op.drop_index(index, table_name=table)
    for table, name, _, _ in reversed(COLUMNS):
        op.drop_column(table, name)

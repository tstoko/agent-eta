"""key scopes, retention, training permission, erasure and invalidation

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
STAMP = sa.DateTime(timezone=True)

# Plain ADD/DROP COLUMN on purpose, as in 0003. Existing keys can do what they could do before;
# deleting, exporting and changing settings needs a key made for it.
COLUMNS = (
    ("workspaces", "deletion_seq", sa.BigInteger(), "0"),
    ("api_keys", "scopes", sa.String(64), "ingest read"),
    ("api_keys", "expires_at", STAMP, None),
    ("api_keys", "last_used_at", STAMP, None),
    ("data_sources", "withdrawn_digest", sa.String(64), None),
    ("data_sources", "withdrawn_at", STAMP, None),
    ("data_sources", "withdrawn_reason", sa.String(200), None),
    ("training_snapshots", "invalidated_at", STAMP, None),
    ("training_snapshots", "invalidated_reason", sa.String(300), None),
    ("evaluation_runs", "invalidated_at", STAMP, None),
    ("evaluation_runs", "invalidated_reason", sa.String(300), None),
)
INDEXES = (
    ("ix_runs_ws_updated", "runs", ["workspace_id", "updated_at"]),
    ("ix_predictions_ws_time", "predictions", ["workspace_id", "generated_at"]),
    ("ix_workflow_forecasts_ws_time", "workflow_forecasts", ["workspace_id", "generated_at"]),
)
TABLES = ("maintenance_leases", "deleted_runs", "training_permissions", "retention_settings")


def _of_workspace() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE")


def upgrade() -> None:
    for table, name, kind, default in COLUMNS:
        op.add_column(
            table, sa.Column(name, kind, nullable=default is None, server_default=default)
        )
    for index, table, columns in INDEXES:
        op.create_index(index, table, columns)
    op.create_table(
        "retention_settings",
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("run_days", sa.Integer(), nullable=True),
        sa.Column("forecast_days", sa.Integer(), nullable=True),
        sa.Column("updated_at", STAMP, nullable=False),
        _of_workspace(),
        sa.PrimaryKeyConstraint("workspace_id"),
    )
    op.create_table(
        "training_permissions",
        sa.Column("id", BIG_ID, autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("statement_version", sa.String(32), nullable=False),
        sa.Column("decided_at", STAMP, nullable=False),
        sa.Column("recorded_via", sa.String(16), nullable=False),
        _of_workspace(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_training_permissions_ws", "training_permissions", ["workspace_id", "id"])
    op.create_table(
        "deleted_runs",
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("run_digest", sa.String(64), nullable=False),
        sa.Column("deleted_at", STAMP, nullable=False),
        _of_workspace(),
        sa.PrimaryKeyConstraint("workspace_id", "run_digest"),
    )
    op.create_table(
        "maintenance_leases",
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("leased_until", STAMP, nullable=True),
        sa.Column("last_finished_at", STAMP, nullable=True),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    # The older server gives every key the right to send and read, for ever. A key that was
    # narrower or limited in time must not become more powerful by that.
    op.execute(
        "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP WHERE revoked_at IS NULL AND "
        "(expires_at IS NOT NULL OR scopes NOT LIKE '%ingest%' OR scopes NOT LIKE '%read%')"
    )
    for table in TABLES:
        op.drop_table(table)
    for index, table, _ in INDEXES:
        op.drop_index(index, table_name=table)
    for table, name, _, _ in reversed(COLUMNS):
        op.drop_column(table, name)

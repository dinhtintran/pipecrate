"""Schedules, pausing, and notification channels.

Revision ID: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("connections") as table:
        table.add_column(sa.Column("schedule", sa.JSON, nullable=True))
        table.add_column(sa.Column("paused", sa.Boolean, nullable=False,
                                   server_default=sa.false()))
        table.add_column(sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True))
        table.create_index("ix_connections_next_run_at", ["next_run_at"])
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("config", sa.JSON, nullable=False),
        sa.Column("secret", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_ok", sa.Boolean, nullable=True),
        sa.Column("last_test_message", sa.Text, nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_send_error", sa.Text, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("notification_channels")
    with op.batch_alter_table("connections") as table:
        table.drop_index("ix_connections_next_run_at")
        table.drop_column("next_run_at")
        table.drop_column("paused")
        table.drop_column("schedule")

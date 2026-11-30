"""Transformations; runs belong to a connection or a transformation.

Revision ID: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transformations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("sql", sa.Text, nullable=False),
        sa.Column("target_schema", sa.String(128), nullable=False),
        sa.Column("target_table", sa.String(128), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("keys", sa.JSON, nullable=False),
        sa.Column("schedule", sa.JSON, nullable=True),
        sa.Column("paused", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("after_connection_id", sa.Integer,
                  sa.ForeignKey("connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("target_schema", "target_table", name="uq_transformations_target"),
    )
    op.create_index("ix_transformations_next_run_at", "transformations", ["next_run_at"])
    op.create_index("ix_transformations_after_connection_id", "transformations",
                    ["after_connection_id"])
    with op.batch_alter_table("runs") as table:
        table.alter_column("connection_id", existing_type=sa.Integer, nullable=True)
        table.add_column(sa.Column("transformation_id", sa.Integer, nullable=True))
        table.create_foreign_key("fk_runs_transformation_id", "transformations",
                                 ["transformation_id"], ["id"], ondelete="CASCADE")
        table.create_index("ix_runs_transformation_id", ["transformation_id"])
        table.create_check_constraint(
            "ck_runs_one_owner", "(connection_id IS NULL) <> (transformation_id IS NULL)")


def downgrade() -> None:
    op.execute("DELETE FROM runs WHERE connection_id IS NULL")
    with op.batch_alter_table("runs") as table:
        table.drop_constraint("ck_runs_one_owner", type_="check")
        table.drop_index("ix_runs_transformation_id")
        table.drop_constraint("fk_runs_transformation_id", type_="foreignkey")
        table.drop_column("transformation_id")
        table.alter_column("connection_id", existing_type=sa.Integer, nullable=False)
    op.drop_table("transformations")

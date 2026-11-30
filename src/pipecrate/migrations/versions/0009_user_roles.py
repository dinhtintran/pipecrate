"""User roles and temporary passwords.

Revision ID: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as table:
        table.add_column(sa.Column("role", sa.String(16), nullable=False,
                                   server_default="viewer"))
        table.add_column(sa.Column("must_change_password", sa.Boolean, nullable=False,
                                   server_default=sa.false()))
    op.execute("UPDATE users SET role = 'admin' WHERE is_admin")
    with op.batch_alter_table("users") as table:
        table.drop_column("is_admin")


def downgrade() -> None:
    with op.batch_alter_table("users") as table:
        table.add_column(sa.Column("is_admin", sa.Boolean, nullable=False,
                                   server_default=sa.false()))
    op.execute("UPDATE users SET is_admin = (role = 'admin')")
    with op.batch_alter_table("users") as table:
        table.drop_column("must_change_password")
        table.drop_column("role")

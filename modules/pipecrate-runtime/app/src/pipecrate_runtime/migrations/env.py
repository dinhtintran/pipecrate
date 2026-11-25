"""Alembic environment. Migrations run in-process on the connection passed by Database.migrate."""

from alembic import context

from pipecrate_runtime.db import Base

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
with context.begin_transaction():
    context.run_migrations()

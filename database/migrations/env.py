"""Alembic runs inside llm_control.migrate, which hands over an open connection of the database owner."""

from alembic import context

context.configure(connection=context.config.attributes["connection"])
with context.begin_transaction():
    context.run_migrations()

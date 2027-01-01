"""The model catalog (step 1.15).

The tables came with the first schema. A connected model is reached by its name, at its provider, as its kind, so the
platform owner may not change those while a company has it connected. Deployments belong to companies and are hidden
from region-wide work, so one function answers only whether any company has the model connected, nothing else.

Revision ID: 0008
"""

from alembic import op

CONNECTED = """create function catalog.model_is_connected(model uuid) returns boolean
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select exists (select from gateway.deployments d where d.model_id = model)
$$;"""

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute(CONNECTED)
    op.execute("revoke execute on function catalog.model_is_connected(uuid) from public")
    op.execute("grant execute on function catalog.model_is_connected(uuid) to app_platform")


def downgrade() -> None:
    op.execute("drop function catalog.model_is_connected(uuid)")

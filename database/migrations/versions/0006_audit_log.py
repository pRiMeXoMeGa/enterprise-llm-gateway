"""The audit log's newest fingerprints (step 1.11).

The Worker copies the newest fingerprint of every log, each organization's and the region's, to a separate place
every hour. It may not read the logs themselves, so it gets only this function: the newest position and fingerprint
of each log, and nothing else of any entry.

Revision ID: 0006
"""

from alembic import op

HEADS = """create function ops.audit_heads()
returns table (organization_id uuid, last_position bigint, entry_hash bytea)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select distinct on (e.organization_id) e.organization_id, e.position, e.entry_hash
  from ops.audit_events e order by e.organization_id, e.position desc
$$;"""

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute(HEADS)
    op.execute("revoke execute on function ops.audit_heads() from public")
    op.execute("grant execute on function ops.audit_heads() to app_worker")


def downgrade() -> None:
    op.execute("drop function ops.audit_heads()")

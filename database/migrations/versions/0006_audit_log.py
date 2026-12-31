"""The audit log's newest fingerprints (step 1.11).

The Worker copies the newest fingerprint of every log, each organization's and the region's, to a separate place
every hour. It may not read the logs themselves, so it gets only this function: the newest position and fingerprint
of each log, and nothing else of any entry.

Numbering a new entry now finds the newest one through the index, instead of reading the whole log each time.

Revision ID: 0006
"""

from alembic import op

HEADS = """create function ops.audit_heads()
returns table (organization_id uuid, last_position bigint, entry_hash bytea)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select o.id, h.position, h.entry_hash from tenancy.organizations o
  cross join lateral (select e.position, e.entry_hash from ops.audit_events e
                      where e.organization_id = o.id order by e.position desc limit 1) h
  union all
  (select null, e.position, e.entry_hash from ops.audit_events e
   where e.organization_id is null order by e.position desc limit 1)
$$;"""

TRIGGER = """create or replace function ops.audit_before_insert() returns trigger
language plpgsql security definer set search_path = pg_catalog, ops as $$
declare last_position bigint; last_hash bytea;
begin
  perform pg_advisory_xact_lock(hashtextextended('audit:' || coalesce(new.organization_id::text,'region'), 0));
  -- "=" and "is null" find the newest entry through the index; "is not distinct from" would read the whole log.
  if new.organization_id is null then
    select position, entry_hash into last_position, last_hash from ops.audit_events
     where organization_id is null order by position desc limit 1;
  else
    select position, entry_hash into last_position, last_hash from ops.audit_events
     where organization_id = new.organization_id order by position desc limit 1;
  end if;
  new.position      := coalesce(last_position, 0) + 1;
  new.previous_hash := coalesce(last_hash, '\\x00'::bytea);
  new.entry_hash    := ops.audit_entry_hash(new);
  return new;
end $$;"""

OLD_TRIGGER = """create or replace function ops.audit_before_insert() returns trigger
language plpgsql security definer set search_path = pg_catalog, ops as $$
declare last_position bigint; last_hash bytea;
begin
  perform pg_advisory_xact_lock(hashtextextended('audit:' || coalesce(new.organization_id::text,'region'), 0));
  select position, entry_hash into last_position, last_hash from ops.audit_events
   where organization_id is not distinct from new.organization_id order by position desc limit 1;
  new.position      := coalesce(last_position, 0) + 1;
  new.previous_hash := coalesce(last_hash, '\\x00'::bytea);
  new.entry_hash    := ops.audit_entry_hash(new);
  return new;
end $$;"""

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute(TRIGGER)
    op.execute(HEADS)
    op.execute("revoke execute on function ops.audit_heads() from public")
    op.execute("grant execute on function ops.audit_heads() to app_worker")


def downgrade() -> None:
    op.execute("drop function ops.audit_heads()")
    op.execute(OLD_TRIGGER)

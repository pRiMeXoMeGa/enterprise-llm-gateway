"""An audit entry locks its organization before its log, the order every change uses.

An entry used to lock its log and only then check that its organization exists, which waits for a change that holds
the organization. A change that had already locked the organization, and then wrote its own entry, waited for the
log. Each waited for the other. The Worker saw this when a Gateway copy moved to a new settings version while the
organization's models were being changed.

Revision ID: 0010
"""

from alembic import op

TRIGGER = """create or replace function ops.audit_before_insert() returns trigger
language plpgsql security definer set search_path = pg_catalog, ops as $$
declare last_position bigint; last_hash bytea;
begin
  -- The organization first, then its log: the check of the reference would otherwise wait while holding the log.
  if new.organization_id is not null then
    perform from tenancy.organizations where id = new.organization_id for key share;
  end if;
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

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    op.execute(TRIGGER)


def downgrade() -> None:
    op.execute(OLD_TRIGGER)

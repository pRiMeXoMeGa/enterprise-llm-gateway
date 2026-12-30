"""Microsoft company sign-in (step 1.08): roles that follow Entra, and domains that only a proof makes unique.

At each Microsoft sign-in, the sign-in code adds the roles that the organization's role links give, and removes
those that came from a role link once Entra no longer gives them. A role given by a person is marked apart and
never removed this way. Before, the sign-in code could only add roles. It still cannot change one, and the
database lets it remove only roles from Microsoft and roles that ran out.

A domain is unique only once proved. Several organizations may add one; the first to prove it keeps it, and
proving it removes the others' unproved claims, each with an audit entry in that organization's log.

Revision ID: 0004
"""

from alembic import op

REMOVE_UNPROVED_CLAIMS = """
create function tenancy.remove_unproved_claims(claimed citext) returns int
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare r record; removed int := 0;
begin
  if not exists (select from tenancy.organization_domains d where d.domain = claimed
                 and d.organization_id = ops.current_organization() and d.verified_at is not null) then
    raise exception 'Only the organization that proved this domain may remove other claims to it';
  end if;
  for r in delete from tenancy.organization_domains d where d.domain = claimed and d.verified_at is null
           and d.organization_id <> ops.current_organization() returning d.organization_id loop
    insert into ops.audit_events (organization_id, actor_kind, action, is_write, resource_kind, resource_id, reason)
    values (r.organization_id, 'system', 'domain.remove', true, 'domain', claimed, 'Proved by another organization');
    removed := removed + 1;
  end loop;
  return removed;
end $$;
"""

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("alter table tenancy.role_assignments add column from_microsoft boolean not null default false")
    op.execute("grant delete on tenancy.role_assignments to app_sign_in")
    op.execute(
        "create policy sign_in_removes on tenancy.role_assignments as restrictive for delete to app_sign_in"
        " using (from_microsoft or expires_at <= now())"
    )
    op.execute("alter table tenancy.organization_domains drop constraint organization_domains_domain_key")
    op.execute(
        "create unique index one_proved_owner on tenancy.organization_domains (domain) where verified_at is not null"
    )
    op.execute(REMOVE_UNPROVED_CLAIMS)
    op.execute("revoke execute on function tenancy.remove_unproved_claims(citext) from public")
    op.execute("grant execute on function tenancy.remove_unproved_claims(citext) to app_control")

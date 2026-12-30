"""Organizations, people and invitations (step 1.09).

- A platform owner creates an organization together with the invitation of its first administrator, in one
  step, so the platform login may now add that invitation.
- Someone who signs up from an invitation joins once the address is confirmed. The link that confirms it
  carries the invitation, so confirming the address accepts it in the same step.
- Accepting an invitation that names a team puts the person in that team.
- A platform owner's totals show each organization's own monthly budget too.

Revision ID: 0005
"""

from alembic import op

OLD_TOTALS = """create function ops.organization_totals(from_time timestamptz, until_time timestamptz)
returns table (organization_id uuid, people bigint, requests bigint, requests_without_price bigint, cost_usd numeric)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select o.id,
         (select count(*) from tenancy.organization_members m where m.organization_id = o.id and m.status = 'active'),
         count(r.id), count(r.id) filter (where r.cost_usd is null), coalesce(sum(r.cost_usd), 0)
  from tenancy.organizations o
  left join usage.requests r on r.organization_id = o.id and r.started_at >= from_time and r.started_at < until_time
  group by o.id
$$;"""

TOTALS = """create function ops.organization_totals(from_time timestamptz, until_time timestamptz)
returns table (organization_id uuid, people bigint, requests bigint, requests_without_price bigint, cost_usd numeric,
               monthly_budget_usd numeric)
language sql stable security definer set search_path = pg_catalog, pg_temp as $$
  select o.id,
         (select count(*) from tenancy.organization_members m where m.organization_id = o.id and m.status = 'active'),
         count(r.id), count(r.id) filter (where r.cost_usd is null), coalesce(sum(r.cost_usd), 0),
         -- The organization's own monthly budget: not one of a project, team, person or key.
         (select b.amount_usd from gateway.budgets b where b.organization_id = o.id and b.period = 'month'
            and b.status = 'active' and b.project_id is null and b.team_id is null and b.user_id is null
            and b.api_key_id is null)
  from tenancy.organizations o
  left join usage.requests r on r.organization_id = o.id and r.started_at >= from_time and r.started_at < until_time
  group by o.id
$$;"""


def _totals(definition: str) -> None:
    # A function that returns other columns cannot be replaced in place.
    op.execute("drop function ops.organization_totals(timestamptz, timestamptz)")
    op.execute(definition)
    op.execute("revoke execute on function ops.organization_totals(timestamptz, timestamptz) from public")
    op.execute("grant execute on function ops.organization_totals(timestamptz, timestamptz) to app_platform")


revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("grant insert on tenancy.invitations to app_platform")
    op.execute(
        "alter table identity.one_time_tokens add column invitation_id uuid references tenancy.invitations,"
        " add constraint invitation_only_to_confirm check (invitation_id is null or purpose = 'verify_email')"
    )
    op.execute("grant insert on tenancy.team_members to app_sign_in")
    op.execute("create policy sign_in on tenancy.team_members for insert to app_sign_in with check (true)")
    _totals(TOTALS)


def downgrade() -> None:
    _totals(OLD_TOTALS)
    op.execute("drop policy sign_in on tenancy.team_members")
    op.execute("revoke insert on tenancy.team_members from app_sign_in")
    op.execute("alter table identity.one_time_tokens drop column invitation_id")
    op.execute("revoke insert on tenancy.invitations from app_platform")

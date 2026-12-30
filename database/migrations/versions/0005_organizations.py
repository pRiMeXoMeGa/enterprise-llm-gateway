"""Organizations, people and invitations (step 1.09).

- A platform owner creates an organization together with the invitation of its first administrator, in one
  step, so the platform login may now add that invitation.
- Someone who signs up from an invitation joins once the address is confirmed. The link that confirms it
  carries the invitation, so confirming the address accepts it in the same step.
- Accepting an invitation that names a team puts the person in that team.

Revision ID: 0005
"""

from alembic import op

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


def downgrade() -> None:
    op.execute("drop policy sign_in on tenancy.team_members")
    op.execute("revoke insert on tenancy.team_members from app_sign_in")
    op.execute("alter table identity.one_time_tokens drop column invitation_id")
    op.execute("revoke insert on tenancy.invitations from app_platform")

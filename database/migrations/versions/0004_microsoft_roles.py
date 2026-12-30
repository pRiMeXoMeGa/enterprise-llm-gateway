"""Roles from Microsoft stay in step with the person's Entra roles (step 1.08).

At each Microsoft sign-in, the sign-in code adds the roles that the organization's role links give, and removes
those that came from a role link once Entra no longer gives them. A role given by a person is marked apart and
never removed this way. Before, the sign-in code could only add roles. It still cannot change one.

Revision ID: 0004
"""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("alter table tenancy.role_assignments add column from_microsoft boolean not null default false")
    op.execute("grant delete on tenancy.role_assignments to app_sign_in")

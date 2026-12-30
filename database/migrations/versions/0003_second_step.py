"""The second step (step 1.07).

- second_factors.last_code_step: the time step of the last code accepted from an authenticator app, so the same
  code is never accepted twice, also not by two requests at the same moment.
- password_logins.short_password: the password has fewer than 15 characters. That is allowed only with a second
  step, so the last second step cannot be removed while it is true. It is set whenever the password is set or used.

Revision ID: 0003
"""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("alter table identity.second_factors add column last_code_step bigint")
    op.execute("alter table identity.password_logins add column short_password boolean not null default false")

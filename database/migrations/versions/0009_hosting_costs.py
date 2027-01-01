"""Hosting costs of one model never overlap (step 1.16).

The idle cost of our own servers is their hosting cost minus the internal rate charged to requests. Two costs for the
same time would count that time twice, so the database refuses them. A new cost may start where the last one ended.

Revision ID: 0009
"""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    op.execute(
        "alter table usage.hosting_costs add constraint one_cost_at_a_time exclude using gist"
        " (deployment_id with =, tstzrange(starts_at, ends_at) with &&)"
    )


def downgrade() -> None:
    op.execute("alter table usage.hosting_costs drop constraint one_cost_at_a_time")

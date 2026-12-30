"""A link to confirm an email address carries the password of its own sign-up (review of steps 1.01 to 1.05).

Before, an address that was not confirmed yet kept the first sign-up's password. Whoever signed up first with
someone else's address could then sign in once the owner confirmed it. Now the confirming link decides.

Revision ID: 0002
"""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute(
        "alter table identity.one_time_tokens add column password_hash text"
        " check (password_hash is null or (password_hash like '$argon2id$%' and purpose = 'verify_email'))"
    )

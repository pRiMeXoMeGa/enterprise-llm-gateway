"""The first database: schema.sql as designed in step 1.01.

0001_schema.sql is a frozen copy of database/schema.sql. Never edit it or this file. A later change gets its
own migration, and schema.sql is updated with it; a test checks that the two always build the same database.

Revision ID: 0001
"""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    # Several statements with no parameters run in one call, as psql would run the file.
    op.get_bind().connection.driver_connection.execute(
        Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").encode()
    )

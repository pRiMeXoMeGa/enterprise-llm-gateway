"""IDs made by the application: UUID version 7, which sort by the time they were made."""

import uuid


def new_id() -> uuid.UUID:
    return uuid.uuid7()

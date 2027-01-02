"""The time limits of a call, as docs/architecture/gateway-internals.md#time-limits lists them, in seconds.

The whole request will be set for each route in step 1.24; until then every call has the start values.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class TimeLimits:
    connect: float = 5.0  # connecting to a provider
    first_part: float = 60.0  # waiting for the first part of a reply; a normal answer is its own first part
    silence: float = 30.0  # between two parts of a stream
    whole: float = 120.0  # the whole request, from its arrival to its last part


START = TimeLimits()

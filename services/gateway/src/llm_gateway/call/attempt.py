"""Step 6 of a call: call the model. Retry or fall back if needed. From step 1.19.

Each try at a model is an attempt of its own, with its own child span in the trace. A request is not an
attempt: one request can make several.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from llm_gateway.call import Call


@contextmanager
def attempt(call: Call, deployment_id: str) -> Iterator[None]:
    """One try at one connected model. Only the numbers and names of the try are traced, never its content."""
    call.attempts += 1
    with call.tracer.start_as_current_span(
        "attempt",
        attributes={"gateway.attempt": call.attempts, "gateway.deployment_id": deployment_id},
        record_exception=False,
        set_status_on_exception=False,
    ):
        yield


async def run(call: Call) -> None:
    """Nothing to do until step 1.19."""

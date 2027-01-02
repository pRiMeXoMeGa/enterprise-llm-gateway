"""Step 6 of a call: call the model. Retry or fall back if needed (from step 1.24).

Each try at a model is an attempt of its own, with its own child span in the trace. A request is not an
attempt: one request can make several.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from llm_gateway.adapters.registry import ADAPTERS
from llm_gateway.call import Call
from llm_gateway.providers import Providers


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


class Attempter:
    def __init__(self, providers: Providers) -> None:
        self._providers = providers

    async def run(self, call: Call) -> None:
        if call.deployment is None or call.account is None or call.sent is None:
            return
        adapter = ADAPTERS[call.account["connection_type"]]
        body = adapter.request(call.sent, call.deployment["provider_model_name"])
        with attempt(call, call.deployment["id"]):
            sent = await self._providers.post(call.account, adapter.path, body)
            if sent.status != 200:
                raise adapter.error(sent.status, sent.headers)
            call.answer = adapter.reply(sent.data)


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""

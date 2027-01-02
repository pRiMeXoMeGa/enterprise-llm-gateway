"""Step 6 of a call: call the model. Retry or fall back if needed (from step 1.24).

Each try at a model is an attempt of its own, with its own child span in the trace. A request is not an
attempt: one request can make several.

The first part of a reply must come within the time limit for it: a normal answer is its own first part, and a
stream is opened here and its first part read, so a provider that fails before it starts is answered like any
other. Step 7 passes on the rest.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry.trace import Span

from llm_gateway.adapters.registry import ADAPTERS
from llm_gateway.call import Call
from llm_gateway.errors import GatewayError
from llm_gateway.limits import START, TimeLimits
from llm_gateway.providers import Events, Providers


@contextmanager
def attempt(call: Call, deployment_id: str) -> Iterator[Span]:
    """One try at one connected model. Only the numbers and names of the try are traced, never its content."""
    call.attempts += 1
    with call.tracer.start_as_current_span(
        "attempt",
        attributes={"gateway.attempt": call.attempts, "gateway.deployment_id": deployment_id},
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        yield span


class Attempter:
    def __init__(self, providers: Providers, limits: TimeLimits = START) -> None:
        self._providers, self._limits = providers, limits

    async def run(self, call: Call) -> None:
        if call.deployment is None or call.account is None or call.sent is None:
            return
        assert call.speaks is not None
        adapter = ADAPTERS[call.account["connection_type"]][call.speaks]
        body = adapter.request(call.sent, call.deployment["provider_model_name"])
        loop = asyncio.get_running_loop()
        started = loop.time()
        by = min(started + self._limits.first_part, call.deadline)
        with attempt(call, call.deployment["id"]) as span:
            if call.sent.get("stream"):
                opened = await self._providers.open(call.account, adapter.path, body, by)
                if not isinstance(opened, Events):
                    raise adapter.error(opened.status, opened.headers)
                try:
                    first = await opened.next(by)
                    if first is None:
                        raise GatewayError("provider_error", message="The provider's stream was empty.")
                    call.first_piece = adapter.piece(first)
                except BaseException:
                    await opened.aclose()  # also when the caller left: closing stops the model
                    raise
                call.events = opened
            else:
                sent = await self._providers.post(call.account, adapter.path, body, by)
                if sent.status != 200:
                    raise adapter.error(sent.status, sent.headers)
                call.answer = adapter.reply(sent.data, body)
            span.set_attribute("gateway.first_part_ms", round((loop.time() - started) * 1000))


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""

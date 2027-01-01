"""Runs one call through its nine steps, in order, each in a span of its own under one span for the call.

- A step that refuses the call raises a GatewayError, and the steps after it do not run, with two exceptions.
- A reserved cost is always given back or corrected (step 8), also when the call failed.
- A call of a known caller is always recorded (step 9), also when it was refused. A caller who was never
  identified is not saved, as the API file says for invalid_key and wrong_region.
- Traces hold names, numbers and error codes only. Exceptions are not recorded in them, because their words
  can hold anything.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from opentelemetry.trace import Status, StatusCode, Tracer

from llm_gateway.call import Call, attempt, check, estimate, identify, record, reply, reserve, route, settle
from llm_gateway.errors import GatewayError


@dataclass(frozen=True)
class Stage:
    name: str
    run: Callable[[Call], Awaitable[None]]


STAGES = tuple(
    Stage(m.__name__.rsplit(".", 1)[1], m.run)
    for m in (identify, check, route, estimate, reserve, attempt, reply, settle, record)
)
log = logging.getLogger(__name__)
AFTER = ("settle", "record")  # also run when an earlier step stopped the call


async def handle(call: Call, stages: Sequence[Stage], tracer: Tracer) -> None:
    call.tracer = tracer
    main = [s for s in stages if s.name not in AFTER]
    settle_step, record_step = (next(s for s in stages if s.name == n) for n in AFTER)
    attributes = {"gateway.request_id": call.request_id, "gateway.operation": call.operation}
    with tracer.start_as_current_span(
        "call", attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        failure: Exception | None = None
        try:
            for stage in main:
                await _step(call, stage)
        except Exception as e:
            failure = e
        # Each runs once, and a failure in one never stops the other.
        for stage, needed in ((settle_step, call.reserved), (record_step, call.identified)):
            if failure is None or needed:
                try:
                    await _step(call, stage)
                except Exception as e:
                    failure = failure or e
        if failure is None:
            return
        if not isinstance(failure, GatewayError):
            log.error("The gateway failed during a call", exc_info=failure)  # the log keeps the details
        error = failure if isinstance(failure, GatewayError) else GatewayError("gateway_error")
        span.set_attribute("gateway.error_code", error.code)
        span.set_status(Status(StatusCode.ERROR))
        if error is failure:
            raise error
        raise error from failure


async def _step(call: Call, stage: Stage) -> None:
    with call.tracer.start_as_current_span(
        f"step {stage.name}", record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            await stage.run(call)
        except GatewayError as e:
            span.set_attribute("gateway.error_code", e.code)
            span.set_status(Status(StatusCode.ERROR))
            raise
        except Exception:
            span.set_status(Status(StatusCode.ERROR))
            raise

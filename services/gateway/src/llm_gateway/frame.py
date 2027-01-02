"""Runs one call through its nine steps, in order, each in a span of its own under one span for the call.

- A step that refuses the call raises a GatewayError, and the steps after it do not run, with two exceptions.
- A reserved cost is always given back or corrected (step 8), also when the call failed or was cancelled.
- A call of a known caller is always recorded (step 9), also when it was refused or cancelled, with the
  code of its error. Not saved, as the API file says: a caller who was never identified, and a repeated call
  (request_in_progress, idempotency_mismatch), because the first call is the one recorded.
- A caller who leaves stops the steps before step 8. Steps 8 and 9 always run to their end, as a leave must not lose
  a reservation or a record.
- Traces hold names, numbers and error codes only. Exceptions are not recorded in them, and the log keeps
  only their type and where they happened, because their words can hold anything.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any

from opentelemetry.trace import Status, StatusCode, Tracer

from llm_gateway.call import Call, attempt, check, estimate, identify, record, reply, reserve, route, settle
from llm_gateway.errors import GatewayError, log_crash


@dataclass(frozen=True)
class Stage:
    name: str
    run: Callable[[Call], Awaitable[None]]


type Step = Callable[[Call], Awaitable[None]]


def stages(
    identifier: identify.Identifier,
    *,
    check_step: Step = check.skip,
    route_step: Step = route.skip,
    attempt_step: Step = attempt.skip,
    reply_step: Step = reply.skip,
) -> tuple[Stage, ...]:
    """The nine steps in order. Those that need the published settings or the providers are made with them."""
    return (
        Stage("identify", identifier.run),
        Stage("check", check_step),
        Stage("route", route_step),
        Stage("estimate", estimate.run),
        Stage("reserve", reserve.run),
        Stage("attempt", attempt_step),
        Stage("reply", reply_step),
        Stage("settle", settle.run),
        Stage("record", record.run),
    )


AFTER = ("settle", "record")  # also run when an earlier step stopped the call


async def handle(call: Call, stages: Sequence[Stage], tracer: Tracer) -> None:
    call.tracer = tracer
    main = [s for s in stages if s.name not in AFTER]
    settle_step, record_step = (next(s for s in stages if s.name == n) for n in AFTER)
    attributes = {"gateway.request_id": call.request_id, "gateway.operation": call.operation}
    with tracer.start_as_current_span(
        "call", attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        failure: BaseException | None = None
        try:
            for stage in main:
                await _step(call, stage)
        except BaseException as e:  # also a cancelled call, for example when the caller goes away
            failure = e
        error = _error_of(failure)
        call.error = error.code if error else None
        # Each runs once, and a failure in one never stops the other.
        for stage, needed in ((settle_step, call.reserved), (record_step, _recorded(call, error))):
            if failure is None or needed:
                try:
                    await _to_the_end(_step(call, stage))
                except Exception as e:
                    failure = failure or e
                    error = error or _error_of(e)
        if failure is None:
            return
        if error is not None:
            span.set_attribute("gateway.error_code", error.code)
        span.set_status(Status(StatusCode.ERROR))
        if error is None or error is failure:
            raise failure  # a cancellation stays a cancellation
        raise error from failure


async def _to_the_end(step: Coroutine[Any, Any, None]) -> None:
    """Runs a step to its end, also when the call is cancelled meanwhile: it is protected, and waited for again."""
    running = asyncio.ensure_future(step)
    while True:
        try:
            await asyncio.shield(running)
            return
        except asyncio.CancelledError:
            if running.done():
                running.result()
                return


def _error_of(failure: BaseException | None) -> GatewayError | None:
    """The error the caller gets. None when the call was cancelled, as no one is left to answer."""
    if failure is None or isinstance(failure, GatewayError):
        return failure
    if not isinstance(failure, Exception):
        return None
    log_crash("The gateway failed during a call", failure)
    return GatewayError("gateway_error")


def _recorded(call: Call, error: GatewayError | None) -> bool:
    """A call of a known caller is recorded, unless its error is one the API file marks "not saved"."""
    return call.identified and (error is None or error.known.recorded_as is not None)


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

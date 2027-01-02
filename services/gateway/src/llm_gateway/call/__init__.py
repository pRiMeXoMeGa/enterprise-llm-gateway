"""One call through the Gateway, and one module for each of its nine steps.

docs/architecture/gateway-internals.md, "The life of one call", says what each step does. Step 1.17 builds the
frame; the later steps fill in the steps, each in its own module.

The body, the request and the answer are kept here for the steps that need them, but are never shown by repr, put
in a trace or logged: a trace gets names, numbers and error codes only.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

from opentelemetry.trace import NoOpTracer, Tracer

if TYPE_CHECKING:
    from starlette.responses import Response

    from llm_gateway.adapters import Adapter, Answer, Piece, Reader
    from llm_gateway.chat_request import Request
    from llm_gateway.pricing import Priced
    from llm_gateway.providers import Events


@dataclass(frozen=True)
class Caller:
    """Who is calling, found in step 1 from a key or a checked token. Never from the request text."""

    organization_id: UUID
    project_id: UUID
    team_id: UUID | None
    user_id: UUID | None
    service_account_id: UUID | None
    api_key_id: UUID | None  # None for a token
    model_ids: frozenset[UUID] | None  # the models a key is limited to; None: every model of the project


@dataclass
class Call:
    operation: str  # chat, responses, embeddings or models
    request_id: str
    authorization: str = field(default="", repr=False)  # the key or token as sent: never logged or traced
    client_ip: str = ""
    asked_project: str | None = None  # the Gateway-Project header, for a token
    asked_team: str | None = None  # the Gateway-Team header, for a token
    caller: Caller | None = None
    identified: bool = False  # the caller is known, so the call is recorded, even when it is refused
    reserved: bool = False  # a cost is reserved, so it must be given back or corrected
    attempts: int = 0  # a request is not an attempt: each try at a model counts here
    error: str | None = None  # the code of the error that ended the call, for the record
    # Reads the body into `body`, up to the size limit. Step 2 calls it, so nothing is read before the caller is known.
    read_body: Callable[[], Awaitable[None]] | None = field(default=None, repr=False)
    body: bytes = field(default=b"", repr=False)  # as sent, up to the size limit
    too_large: bool = False  # the body passed the size limit, so it was not read to its end
    run_id: str = ""  # from the Gateway-Run-Id header, the request, or made here
    run_id_header: str | None = None  # as sent, checked in step 2
    request: Request | None = field(default=None, repr=False)  # checked in step 2
    sent: dict[str, Any] | None = field(default=None, repr=False)  # what goes to the model, after the checks
    model: dict[str, Any] | None = None  # the model asked for, from the published settings
    deployment: dict[str, Any] | None = None  # the connected model chosen in step 3, with its account
    account: dict[str, Any] | None = None
    speaks: str | None = None  # our format the request is in for the adapter: the caller's own, or the other chat
    adapter: Adapter | None = field(default=None, repr=False)  # what speaks to the provider, chosen in step 3
    adjust: bool = False  # the project, or the request, allows changes that do not alter the answer's meaning
    warnings: list[dict[str, str | None]] = field(default_factory=list)  # every change made, for the caller
    answer: Answer | None = field(default=None, repr=False)
    cost: Priced | None = None
    response: Response | None = field(default=None, repr=False)  # the reply, made in step 7
    tracer: Tracer = field(default_factory=NoOpTracer, repr=False)  # set by the frame
    deadline: float = float("inf")  # when the whole request must be over, on the event loop's clock
    input_estimate: int = 0  # about how many tokens the input has, from step 2
    # A streamed reply: the provider's parts, opened in step 6 with the first one read, and passed on in step 7.
    events: Events | None = field(default=None, repr=False)
    first_piece: Piece | None = field(default=None, repr=False)
    reader: Reader | None = field(default=None, repr=False)  # reads the stream's parts, in order
    streaming: asyncio.Event = field(default_factory=asyncio.Event, repr=False)  # the stream can start
    delivered: bool = False  # the caller got the whole reply, so leaving now stops nothing
    stop: Callable[[], None] = field(default=lambda: None, repr=False)  # ends the call when the caller leaves
    stopped: bool = False  # the caller left and the call was told to stop, once

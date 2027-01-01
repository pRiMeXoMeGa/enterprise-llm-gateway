"""One call through the Gateway, and one module for each of its nine steps.

docs/architecture/gateway-internals.md, "The life of one call", says what each step does. Step 1.17 builds the
frame; the later steps fill in the steps, each in its own module. What a call carries is never a prompt: the
body is read by the steps that need it and is not kept here, so it cannot reach a trace or a log.
"""

from dataclasses import dataclass, field
from uuid import UUID

from opentelemetry.trace import NoOpTracer, Tracer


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
    tracer: Tracer = field(default_factory=NoOpTracer, repr=False)  # set by the frame

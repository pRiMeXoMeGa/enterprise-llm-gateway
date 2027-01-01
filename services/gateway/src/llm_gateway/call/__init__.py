"""One call through the Gateway, and one module for each of its nine steps.

docs/architecture/gateway-internals.md, "The life of one call", says what each step does. Step 1.17 builds the
frame; the later steps fill in the steps, each in its own module. What a call carries is never a prompt: the
body is read by the steps that need it and is not kept here, so it cannot reach a trace or a log.
"""

from dataclasses import dataclass, field

from opentelemetry.trace import NoOpTracer, Tracer


@dataclass
class Call:
    operation: str  # chat, responses or embeddings
    request_id: str
    identified: bool = False  # the caller is known, so the call is recorded, even when it is refused
    reserved: bool = False  # a cost is reserved, so it must be given back or corrected
    attempts: int = 0  # a request is not an attempt: each try at a model counts here
    error: str | None = None  # the code of the error that ended the call, for the record
    tracer: Tracer = field(default_factory=NoOpTracer, repr=False)  # set by the frame

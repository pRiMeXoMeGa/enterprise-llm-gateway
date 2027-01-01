"""OpenTelemetry traces, switched off unless TRACES_URL is set.

Only TRACES_URL decides where traces go, and it must be inside the region. OpenTelemetry's own OTEL_
variables can still change how spans are sampled and sent, such as headers or a certificate, but not where.
No automatic instrumentation runs, so no library adds what a call contains. The spans hold names, numbers and
error codes only, as frame.py writes them.
"""

from collections.abc import Callable

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NoOpTracer, Tracer

from llm_gateway.settings import GatewaySettings


def start_traces(settings: GatewaySettings) -> tuple[Tracer, Callable[[], None]]:
    """The tracer of this copy, and what to call when it stops, so the last spans are sent."""
    if settings.traces_url is None:
        return NoOpTracer(), lambda: None
    about = {"service.name": "llm-gateway", "service.instance.id": settings.gateway_name, "region": settings.region}
    provider = TracerProvider(resource=Resource(about))  # not Resource.create, which reads OTEL_ variables
    # Sent in the background, so a slow or missing collector never slows a call.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=str(settings.traces_url), timeout=5)))
    return provider.get_tracer("llm_gateway"), provider.shutdown

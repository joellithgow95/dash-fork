"""OpenTelemetry tracing, exported over OTLP only when an endpoint is set."""

import json
import os
from collections.abc import Generator, Mapping
from contextlib import contextmanager

from opentelemetry import baggage, context
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NoOpTracer, Span, SpanKind, Tracer
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic_ai import Agent, InstrumentationSettings

ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
SERVICE_ENV = "OTEL_SERVICE_NAME"
CAPTURE_ENV = "TELEMETRY_CAPTURE_CONTENT"

CONVERSATION_ID = "gen_ai.conversation.id"
JOB_ID = "dash.job.id"
JOB_KIND = "dash.job.kind"
SESSION_ID = "session.id"
GROUPING_KEYS = (CONVERSATION_ID, JOB_ID, JOB_KIND, SESSION_ID)

GEN_AI_CONVENTION_VERSION = 5
TRACEPARENT = "traceparent"

_propagator = TraceContextTextMapPropagator()
_provider: TracerProvider | None = None
_capture = False


class GroupingProcessor(SpanProcessor):
    """Copy the job's grouping attributes from baggage onto every span that starts."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        """Set the job and conversation attributes carried by the parent context."""
        parent = parent_context or context.get_current()
        for key in GROUPING_KEYS:
            value = baggage.get_baggage(key, parent)
            if isinstance(value, str):
                span.set_attribute(key, value)

    def on_end(self, span: ReadableSpan) -> None:
        """Ignore ended spans."""


def setup(service: str) -> None:
    """Start exporting spans as the given service if OTEL_EXPORTER_OTLP_ENDPOINT is set."""
    if not os.environ.get(ENDPOINT_ENV):
        return
    capture = os.environ.get(CAPTURE_ENV, "").lower() == "true"
    install(BatchSpanProcessor(OTLPSpanExporter()), service, capture_content=capture)


def install(processor: SpanProcessor, service: str, *, capture_content: bool) -> TracerProvider:
    """Trace through the given processor and instrument every Pydantic AI agent."""
    global _provider, _capture
    resource = Resource.create({"service.name": os.environ.get(SERVICE_ENV, service)})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(GroupingProcessor())
    provider.add_span_processor(processor)
    Agent.instrument_all(
        InstrumentationSettings(
            tracer_provider=provider,
            include_content=capture_content,
            include_binary_content=False,
            version=GEN_AI_CONVENTION_VERSION,
        )
    )
    _provider, _capture = provider, capture_content
    return provider


def uninstall() -> None:
    """Stop tracing and flush what the provider holds."""
    global _provider, _capture
    if _provider is not None:
        _provider.shutdown()
    Agent.instrument_all(False)
    _provider, _capture = None, False


def tracer() -> Tracer:
    """Return the tracer of the installed provider, or one that records nothing."""
    return _provider.get_tracer("dash") if _provider else NoOpTracer()


def traceparent() -> str:
    """Return the W3C traceparent of the current span, or an empty string outside a trace."""
    carrier: dict[str, str] = {}
    _propagator.inject(carrier)
    return carrier.get(TRACEPARENT, "")


def _with_parent(parent: str) -> Context | None:
    """Return the context a traceparent describes, or None for an empty one."""
    return _propagator.extract({TRACEPARENT: parent}) if parent else None


def _job_attributes(job_id: str, kind: str, conversation_id: str) -> dict[str, str]:
    """Return the attributes that tell a job and its conversation apart."""
    conversation = {CONVERSATION_ID: conversation_id, SESSION_ID: conversation_id}
    return {JOB_ID: job_id, JOB_KIND: kind, **(conversation if conversation_id else {})}


@contextmanager
def job_span(*, job_id: str, kind: str, conversation_id: str, traceparent: str) -> Generator[Span]:
    """Run a job under a span that continues the trace of the request that queued it."""
    attributes = _job_attributes(job_id, kind, conversation_id)
    ctx = _with_parent(traceparent) or context.get_current()
    for key, value in attributes.items():
        ctx = baggage.set_baggage(key, value, ctx)
    token = context.attach(ctx)
    try:
        with tracer().start_as_current_span(
            f"dash.job {kind}", kind=SpanKind.CONSUMER, attributes=attributes
        ) as span:
            yield span
    finally:
        context.detach(token)


@contextmanager
def publish_span(
    *, job_id: str, kind: str, conversation_id: str, parent: str = ""
) -> Generator[str]:
    """Trace queuing a job and yield the traceparent the worker should continue."""
    with tracer().start_as_current_span(
        f"dash.jobs publish {kind}",
        context=_with_parent(parent),
        kind=SpanKind.PRODUCER,
        attributes=_job_attributes(job_id, kind, conversation_id),
    ):
        yield traceparent()


@contextmanager
def model_span(operation: str, model: str, provider: str) -> Generator[Span]:
    """Trace one model call that Pydantic AI does not make, marking the span on error."""
    attributes = {
        "gen_ai.operation.name": operation,
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": model,
    }
    with tracer().start_as_current_span(
        f"{operation} {model}", kind=SpanKind.CLIENT, attributes=attributes
    ) as span:
        try:
            yield span
        except Exception as ex:
            span.set_attribute("error.type", type(ex).__qualname__)
            raise


def set_usage(
    span: Span, *, input_tokens: int | None = None, output_tokens: int | None = None
) -> None:
    """Record the token counts a provider reported."""
    if input_tokens is not None:
        span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
    if output_tokens is not None:
        span.set_attribute("gen_ai.usage.output_tokens", output_tokens)


def capture(span: Span, key: str, value: str) -> None:
    """Record content on the span only if the operator allowed it."""
    if _capture:
        span.set_attribute(key, value)


def text_message(role: str, text: str) -> str:
    """Return the text as the JSON a gen_ai message attribute holds."""
    parts: Mapping[str, str] = {"type": "text", "content": text}
    return json.dumps([{"role": role, "parts": [parts]}])

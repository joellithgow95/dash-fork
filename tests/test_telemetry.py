import io
import json
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import fakeredis
import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import NoOpTracer, StatusCode
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel

from dash import telemetry
from dash.agent.policy import ToolPolicy
from dash.memory import Bedrock
from dash.queue import Queue
from tests.test_inbox import call, rig

CONVERSATION = "7f6c2f0c-0000-4000-8000-000000000001"


@contextmanager
def tracing(
    *, capture_content: bool = False, service: str = "dash-test"
) -> Generator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    telemetry.install(SimpleSpanProcessor(exporter), service, capture_content=capture_content)
    try:
        yield exporter
    finally:
        telemetry.uninstall()


@pytest.fixture
def spans() -> Generator[InMemorySpanExporter]:
    with tracing() as exporter:
        yield exporter


def attributes(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def named(exporter: InMemorySpanExporter, prefix: str) -> list[ReadableSpan]:
    return [s for s in exporter.get_finished_spans() if s.name.startswith(prefix)]


def trace_id(traceparent: str) -> str:
    return traceparent.split("-")[1]


def everything(exporter: InMemorySpanExporter) -> str:
    return json.dumps([attributes(s) for s in exporter.get_finished_spans()], default=str)


class StubBedrock:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def invoke_model(self, **_: Any) -> dict[str, Any]:
        body = {"embedding": [0.5, 0.25], "inputTextTokenCount": 7}
        return {"body": io.BytesIO(json.dumps(body).encode())}

    def converse(self, **_: Any) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("throttled")
        return {
            "output": {"message": {"content": [{"text": '["The user likes tea."]'}]}},
            "usage": {"inputTokens": 11, "outputTokens": 5},
        }


def bedrock(monkeypatch: pytest.MonkeyPatch, *, fail: bool = False) -> Bedrock:
    def client(*_: Any, **__: Any) -> StubBedrock:
        return StubBedrock(fail=fail)

    monkeypatch.setattr("dash.memory.boto3.client", client)
    return Bedrock("embed-model", "extract-model")


def test_nothing_is_installed_without_an_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(telemetry.ENDPOINT_ENV, raising=False)

    telemetry.setup("dash-worker")

    with telemetry.publish_span(job_id="j1", kind="chat", conversation_id=CONVERSATION) as parent:
        assert parent == ""


def test_an_endpoint_turns_tracing_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(telemetry.ENDPOINT_ENV, "http://collector.invalid:4318")
    try:
        telemetry.setup("dash-worker")
        assert not isinstance(telemetry.tracer(), NoOpTracer)
    finally:
        telemetry.uninstall()


def test_spans_carry_the_name_of_their_service() -> None:
    with tracing(service="dash-worker") as spans, telemetry.model_span("chat", "m", "p"):
        pass

    assert spans.get_finished_spans()[0].resource.attributes["service.name"] == "dash-worker"


def test_the_service_name_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(telemetry.SERVICE_ENV, "dash-staging")

    with tracing(service="dash-worker") as spans, telemetry.model_span("chat", "m", "p"):
        pass

    assert spans.get_finished_spans()[0].resource.attributes["service.name"] == "dash-staging"


def test_every_span_of_a_job_carries_its_conversation(spans: InMemorySpanExporter) -> None:
    with (
        telemetry.job_span(job_id="j1", kind="chat", conversation_id=CONVERSATION, traceparent=""),
        telemetry.model_span("chat", "m", "p"),
    ):
        pass

    for span in spans.get_finished_spans():
        assert attributes(span)[telemetry.SESSION_ID] == CONVERSATION
        assert attributes(span)[telemetry.CONVERSATION_ID] == CONVERSATION
        assert attributes(span)[telemetry.JOB_ID] == "j1"
        assert attributes(span)[telemetry.JOB_KIND] == "chat"
    assert len(spans.get_finished_spans()) == 2


def test_a_job_without_a_conversation_has_only_job_attributes(
    spans: InMemorySpanExporter,
) -> None:
    with telemetry.job_span(job_id="j2", kind="dream", conversation_id="", traceparent=""):
        pass

    got = attributes(spans.get_finished_spans()[0])
    assert (got[telemetry.JOB_ID], got[telemetry.JOB_KIND]) == ("j2", "dream")
    assert telemetry.SESSION_ID not in got


def test_a_job_continues_the_trace_that_queued_it(spans: InMemorySpanExporter) -> None:
    with telemetry.publish_span(job_id="j1", kind="chat", conversation_id=CONVERSATION) as parent:
        pass

    with telemetry.job_span(
        job_id="j1", kind="chat", conversation_id=CONVERSATION, traceparent=parent
    ):
        pass

    published, ran = spans.get_finished_spans()
    assert ran.context.trace_id == published.context.trace_id  # pyright: ignore[reportOptionalMemberAccess]
    assert ran.parent is not None
    assert ran.parent.span_id == published.context.span_id  # pyright: ignore[reportOptionalMemberAccess]


async def test_the_queue_carries_the_trace_to_the_worker(spans: InMemorySpanExporter) -> None:
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    await queue.ensure_group()

    await queue.enqueue(CONVERSATION)

    job = await queue.claim("w1", block_ms=10)
    assert job is not None
    published = named(spans, "dash.jobs publish")[0]
    assert trace_id(job.traceparent) == f"{published.context.trace_id:032x}"  # pyright: ignore[reportOptionalMemberAccess]


async def test_the_queue_adds_no_context_without_telemetry() -> None:
    queue = Queue(fakeredis.FakeAsyncRedis(decode_responses=True))
    await queue.ensure_group()

    await queue.enqueue(CONVERSATION)

    job = await queue.claim("w1", block_ms=10)
    assert job is not None
    assert job.traceparent == ""


async def test_a_turn_is_traced_without_its_content_by_default(
    spans: InMemorySpanExporter,
) -> None:
    r = await rig([call("echo hunter2")], ["All done."], policy=ToolPolicy())

    with telemetry.job_span(
        job_id="t1", kind="chat", conversation_id=str(r.conv_id), traceparent=""
    ):
        await r.chat("t1")

    finished = spans.get_finished_spans()
    assert named(spans, "invoke_agent")
    assert named(spans, "execute_tool run_command")
    assert {attributes(s).get(telemetry.SESSION_ID) for s in finished} == {str(r.conv_id)}
    assert attributes(named(spans, "invoke_agent")[0])[telemetry.CONVERSATION_ID] == str(r.conv_id)
    dump = everything(spans)
    for secret in ("hunter2", "All done.", "push my branch"):
        assert secret not in dump


async def test_a_turn_holds_its_content_when_the_operator_allows_it() -> None:
    r = await rig([call("echo hunter2")], ["All done."], policy=ToolPolicy())

    with tracing(capture_content=True) as spans:
        with telemetry.job_span(
            job_id="t1", kind="chat", conversation_id=str(r.conv_id), traceparent=""
        ):
            await r.chat("t1")

        dump = everything(spans)
    for content in ("hunter2", "All done.", "push my branch"):
        assert content in dump


async def test_an_approval_resume_continues_the_trace_of_the_turn_that_asked(
    spans: InMemorySpanExporter,
) -> None:
    r = await rig([call("git push")], ["Pushed."])
    await r.queue.ensure_group()

    with telemetry.job_span(
        job_id="t1", kind="chat", conversation_id=str(r.conv_id), traceparent=""
    ) as turn:
        await r.chat("t1")
    item = r.inbox.rows[0]
    asked = trace_id(item.data[telemetry.TRACEPARENT])
    assert asked == f"{turn.get_span_context().trace_id:032x}"

    r.client.post(f"/api/inbox/{item.id}/resolve", json={"decision": "allow"})

    resume = await r.queue.claim("w1", block_ms=10)
    assert resume is not None
    assert trace_id(resume.traceparent) == asked


async def test_embedding_spans_report_tokens_and_hide_text(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    await bedrock(monkeypatch).embed("my address is 12 Elm St")

    got = attributes(named(spans, "embeddings embed-model")[0])
    assert got["gen_ai.usage.input_tokens"] == 7
    assert "input.value" not in got


async def test_embedding_spans_hold_text_when_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    with tracing(capture_content=True) as spans:
        await bedrock(monkeypatch).embed("my address is 12 Elm St")

        got = attributes(named(spans, "embeddings embed-model")[0])
    assert got["input.value"] == "my address is 12 Elm St"


async def test_extraction_spans_report_tokens_and_hide_text(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = await bedrock(monkeypatch).extract("I like tea", "Noted")

    assert facts == ["The user likes tea."]
    got = attributes(named(spans, "chat extract-model")[0])
    assert (got["gen_ai.usage.input_tokens"], got["gen_ai.usage.output_tokens"]) == (11, 5)
    assert "gen_ai.input.messages" not in got
    assert "tea" not in everything(spans)


async def test_a_failed_extraction_is_an_error_span_and_still_raises(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(RuntimeError):
        await bedrock(monkeypatch, fail=True).extract("I like tea", "Noted")

    span = named(spans, "chat extract-model")[0]
    assert span.status.status_code == StatusCode.ERROR
    assert attributes(span)["error.type"] == "RuntimeError"


MEMORY = "The user owns a cat named Biscuit."


async def test_memories_in_the_instructions_stay_out_of_spans_by_default(
    spans: InMemorySpanExporter,
) -> None:
    await Agent(TestModel()).run("hello", instructions=MEMORY)

    assert "Biscuit" not in everything(spans)


async def test_memories_in_the_instructions_are_exported_when_allowed() -> None:
    with tracing(capture_content=True) as spans:
        await Agent(TestModel()).run("hello", instructions=MEMORY)

        assert "Biscuit" in everything(spans)

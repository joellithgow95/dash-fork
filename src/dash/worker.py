"""Consumes `dash:jobs`.

`chat` jobs recall memories, run an agent turn, stream it and store new memories.
`resume` jobs continue a turn once a person has answered every approval it waited on.
`update` jobs (from `dash scrape`) store a real-world item as a memory.
"""

import asyncio
import contextlib
import logging
import socket
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from pydantic_ai import CancellationToken, Conversation, DeferredToolResults
from redis.exceptions import RedisError

from dash.agent import Delta, Turn, history
from dash.agent.answers import answers
from dash.agent.deps import Approval, TurnDeps
from dash.agent.engine import OnDelta
from dash.config import DEFAULT_TURN_TIMEOUT_SECONDS
from dash.db import Store
from dash.inbox import APPROVAL, APPROVAL_HOURS
from dash.inbox.db import InboxStore
from dash.memory import (
    DUPLICATE_DISTANCE,
    RELEVANT_DISTANCE,
    Embedder,
    Extractor,
    system_prompt,
)
from dash.queue import RESUME, REVIEW, UPDATE, Job, Queue
from dash.sources.common import Item

log = logging.getLogger(__name__)

# Coalesce deltas so a fast model doesn't write one Redis entry per token.
FLUSH_CHARS = 48
RETRY_SECONDS = 2
LEASE_RENEW_SECONDS = 30
SLOW_JOB_SECONDS = 5 * 60
TIMEOUT_MESSAGE = "The job timed out."
STOP_POLL_SECONDS = 0.5
SWEEP_SECONDS = 60


def record(log: list[dict[str, Any]], kind: str, data: Mapping[str, Any]) -> None:
    """Append an event, merging runs of text or reasoning into one entry."""
    if kind in ("delta", "reasoning") and log and log[-1]["kind"] == kind:
        log[-1]["text"] += data.get("text", "")
    else:
        log.append({"kind": kind, **data})


class AgentRunner(Protocol):
    async def run(
        self,
        conversation: Conversation,
        prompt: str | None,
        *,
        deps: TurnDeps,
        instructions: str | None,
        on_delta: OnDelta,
        cancel: CancellationToken,
        answers: DeferredToolResults | None = None,
    ) -> Turn: ...


class Reviewer(Protocol):
    async def post(self, repo: str, number: int, head_sha: str, body: str) -> str: ...


class Worker:
    def __init__(
        self,
        *,
        store: Store,
        inbox: InboxStore,
        queue: Queue,
        agent: AgentRunner,
        embedder: Embedder,
        extractor: Extractor,
        top_k: int,
        reviewer: Reviewer | None = None,
        turn_timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
    ) -> None:
        self.store = store
        self.inbox = inbox
        self.queue = queue
        self.agent = agent
        self.embedder = embedder
        self.extractor = extractor
        self.top_k = top_k
        self.reviewer = reviewer
        self.turn_timeout_seconds = turn_timeout_seconds
        self.name = f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"

    async def recall(self, text: str) -> list[str]:
        try:
            embedding = await self.embedder.embed(text)
            hits = await self.store.search_memories(embedding, self.top_k)
        except Exception:
            log.exception("memory recall failed")
            return []
        return [m.content for m, dist in hits if dist <= RELEVANT_DISTANCE]

    async def remember(self, user: str, assistant: str) -> int:
        stored = 0
        try:
            for fact in await self.extractor.extract(user, assistant):
                embedding = await self.embedder.embed(fact)
                nearest = await self.store.search_memories(embedding, 1)
                if nearest and nearest[0][1] < DUPLICATE_DISTANCE:
                    continue
                await self.store.add_memory(fact, embedding, source="conversation")
                stored += 1
        except Exception:
            log.exception("memory extraction failed")
        return stored

    async def handle(self, job: Job) -> None:
        # Every inbound job lands on the LIVE timeline before it runs.
        data = (
            {"conversation_id": job.conversation_id, **job.data}
            if job.conversation_id
            else job.data
        )
        await self.store.add_timeline(job.job_id, job.kind, data)
        if job.kind == UPDATE:
            await self.handle_update(job)
        elif job.kind == REVIEW:
            await self.handle_review(job)
        elif job.kind == RESUME:
            await self.handle_resume(job)
        else:
            await self.handle_chat(job)

    async def handle_review(self, job: Job) -> None:
        notice = job.data.get("notice")
        text = notice or await self.handle_chat(job, done=False)
        if text is None:
            return
        if not text.strip():
            await self.queue.emit(job.job_id, "error", message="Empty review.")
            return
        if self.reviewer is None:
            await self.queue.emit(job.job_id, "done", posted=None)
            return
        try:
            url = await self.reviewer.post(
                job.data["repo"], int(job.data["number"]), job.data["head_sha"], text
            )
        except Exception as ex:
            log.exception("posting review failed")
            await self.queue.emit(job.job_id, "error", message=f"github: {ex}")
            return
        await self.queue.emit(job.job_id, "done", posted=url)
        log.info("posted review %s", url)

    async def handle_update(self, job: Job) -> None:
        item = Item.from_dict(job.data)
        text = item.text()
        embedding = await self.embedder.embed(text)
        nearest = await self.store.search_memories(embedding, 1)
        if nearest and nearest[0][1] < DUPLICATE_DISTANCE:
            await self.queue.emit(job.job_id, "done", stored=False)
            return
        source_kind = item.source.split(":", 1)[0]
        await self.store.add_memory(
            text, embedding, source="scrape", tags=[source_kind, item.source]
        )
        await self.queue.emit(job.job_id, "done", stored=True)
        log.info("stored update from %s: %s", item.source, item.title)

    async def conversation(
        self, conversation_id: uuid.UUID, earlier: list[tuple[str, str]]
    ) -> Conversation:
        """Return the stored turn history, or one seeded from the given earlier messages."""
        stored = await self.store.turn_history(conversation_id)
        return history.load(stored) if stored else history.seed(earlier)

    async def answers(
        self, conversation_id: uuid.UUID, conversation: Conversation, *, supersede: bool
    ) -> DeferredToolResults | None:
        """Return the decisions on the calls the conversation waits on, if it waits on any.

        With `supersede`, approvals still open are denied first, because a new message came.
        """
        pending = conversation.deferred_tool_requests
        if pending is None or not pending.approvals:
            return None
        if supersede:
            await self.inbox.supersede(conversation_id)
        return answers(pending, await self.inbox.conversation_approvals(conversation_id))

    async def watch_stop(self, job_id: str, cancel: CancellationToken) -> None:
        """Cancel the turn once someone asks to stop the given job."""
        while True:
            try:
                if await self.queue.stop_requested(job_id):
                    cancel.cancel()
                    return
            except RedisError:
                log.exception("stop check failed for job %s", job_id)
            await asyncio.sleep(STOP_POLL_SECONDS)

    async def handle_chat(self, job: Job, *, done: bool = True) -> str | None:
        conversation_id = uuid.UUID(job.conversation_id)
        messages = await self.store.messages(conversation_id)
        if not messages or messages[-1].role != "user":
            await self.queue.emit(job.job_id, "error", message="No user message to answer.")
            return None
        user_text = messages[-1].content
        memories = await self.recall(user_text)
        conversation = await self.conversation(
            conversation_id, [(m.role, m.content) for m in messages[:-1]]
        )
        decided = await self.answers(conversation_id, conversation, supersede=True)
        ended = await self.run_turn(
            job,
            conversation_id,
            conversation,
            user_text,
            memories=memories,
            decided=decided,
            finish=done,
        )
        if ended is None:
            return None
        if not done:
            return ended[0]
        if ended[1].stopped or ended[1].waiting:
            return None
        stored = await self.remember(user_text, ended[0])
        if stored:
            log.info("stored %d new memories", stored)
        return ended[0]

    async def handle_resume(self, job: Job) -> None:
        conversation_id = uuid.UUID(job.conversation_id)
        stored = await self.store.turn_history(conversation_id)
        conversation = history.load(stored) if stored else None
        decided = (
            await self.answers(conversation_id, conversation, supersede=False)
            if conversation
            else None
        )
        if conversation is None or decided is None:
            await self.queue.emit(job.job_id, "error", message="Nothing to resume.")
            return
        await self.run_turn(job, conversation_id, conversation, None, decided=decided)

    async def run_turn(
        self,
        job: Job,
        conversation_id: uuid.UUID,
        conversation: Conversation,
        prompt: str | None,
        *,
        memories: list[str] | None = None,
        decided: DeferredToolResults | None = None,
        finish: bool = True,
    ) -> tuple[str, Turn] | None:
        """Run, stream and store a turn. Return its reply and how it ended, or None if it failed.

        With `finish` false the turn does not end the job: its caller reports the outcome.
        """
        # Everything the UI is shown, in order, so the reply can be rebuilt after a reload.
        trail: list[dict[str, Any]] = []

        async def emit(kind: str, **data: Any) -> None:
            await self.queue.emit(job.job_id, kind, **data)
            record(trail, kind, data)

        if memories:
            await emit("memories", items=memories)

        reply: list[str] = []
        buffers = {"text": "", "reasoning": ""}
        events = {"text": "delta", "reasoning": "reasoning"}

        async def flush(kind: str) -> None:
            if buffers[kind]:
                await emit(events[kind], text=buffers[kind])
                buffers[kind] = ""

        async def on_delta(delta: Delta) -> None:
            if delta.kind in buffers:
                other = "reasoning" if delta.kind == "text" else "text"
                await flush(other)
                if delta.kind == "text":
                    reply.append(delta.text)
                buffers[delta.kind] += delta.text
                if len(buffers[delta.kind]) >= FLUSH_CHARS:
                    await flush(delta.kind)
            else:
                await flush("reasoning")
                await flush("text")
                await emit(delta.kind, **delta.data)

        approved = tuple(Approval(r.tool, r.args) for r in await self.inbox.rules())
        deps = TurnDeps(conversation_id, job.job_id, approved)
        cancel = CancellationToken()
        watcher = asyncio.create_task(self.watch_stop(job.job_id, cancel))
        try:
            turn = await self.agent.run(
                conversation,
                prompt,
                deps=deps,
                instructions=system_prompt(memories or []),
                on_delta=on_delta,
                cancel=cancel,
                answers=decided,
            )
        except Exception as ex:
            log.exception("agent turn failed")
            await self.queue.emit(job.job_id, "error", message=f"agent: {ex}")
            return None
        finally:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
        await flush("reasoning")
        await flush("text")

        awaiting: list[int] = []
        for call in turn.waiting:
            item = await self.inbox.add(
                kind=APPROVAL,
                title=f"Run {call.tool}?",
                body=call.label,
                data={
                    "tool": call.tool,
                    "args": call.args,
                    "tool_call_id": call.tool_call_id,
                    "label": call.label,
                },
                conversation_id=conversation_id,
                job_id=job.job_id,
            )
            awaiting.append(item.id)
            await emit(
                "approval",
                item_id=item.id,
                conversation_id=str(conversation_id),
                tool=call.tool,
                label=call.label,
                toolCallId=call.tool_call_id,
            )

        text = "".join(reply)
        message = await self.store.add_message(conversation_id, "assistant", text, trail)
        await self.store.save_turn_history(conversation_id, history.dump(turn.conversation))
        if not finish:
            return text, turn
        finished: dict[str, Any] = {"message_id": message.id}
        if turn.stopped:
            finished["stopped"] = True
        if awaiting:
            finished["awaiting"] = awaiting
        await self.queue.emit(job.job_id, "done", **finished)
        return text, turn

    async def sweep(self, now: datetime | None = None) -> None:
        """Expire stale approvals and prune dead queue consumers."""
        now = now or datetime.now(UTC)
        await self.expire_approvals(now)
        await self.prune_consumers()

    async def prune_consumers(self) -> None:
        """Delete queue consumers left behind by dead workers."""
        try:
            removed = await self.queue.prune_consumers()
        except RedisError:
            log.exception("pruning consumers failed")
            return
        if removed:
            log.info("removed %d stale consumers", removed)

    async def expire_approvals(self, now: datetime) -> None:
        """Expire approvals nobody answered in time."""
        before = now - timedelta(hours=APPROVAL_HOURS)
        try:
            expired = await self.inbox.expire(before)
        except Exception:
            log.exception("approval expiry failed")
            return
        if expired:
            log.info("expired %d approvals", expired)

    async def renew_lease(self, job: Job) -> None:
        """Keep the job's pending entry fresh so no other worker claims it."""
        while True:
            await asyncio.sleep(LEASE_RENEW_SECONDS)
            try:
                await self.queue.renew(self.name, job)
            except RedisError:
                log.exception("lease renewal for job %s failed, retrying", job.job_id)

    async def time_out(self, job: Job) -> None:
        """End a job that ran past its deadline and tell the browser."""
        log.error("job %s timed out after %.0f s", job.job_id, self.turn_timeout_seconds)
        if not await self.queue.has_ended(job.job_id):
            await self.queue.emit(job.job_id, "error", message=TIMEOUT_MESSAGE)

    async def process(self, job: Job) -> None:
        """Run a job under a lease and a deadline, then ack it."""
        started = time.monotonic()
        lease = asyncio.create_task(self.renew_lease(job))
        deadline = asyncio.timeout(self.turn_timeout_seconds)
        try:
            async with deadline:
                await self.handle(job)
        except Exception as ex:
            if deadline.expired():
                await self.time_out(job)
            else:
                log.exception("job %s failed", job.job_id)
                await self.queue.emit(job.job_id, "error", message=str(ex))
        finally:
            lease.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await lease
        elapsed = time.monotonic() - started
        level = logging.WARNING if elapsed > SLOW_JOB_SECONDS else logging.INFO
        log.log(level, "job %s (%s) took %.1f s", job.job_id, job.kind, elapsed)
        await self.queue.ack(job)
    async def run(self, stop: asyncio.Event | None = None) -> None:
        await self.queue.ensure_group()
        log.info("worker %s waiting for jobs", self.name)
        swept = 0.0
        while not (stop and stop.is_set()):
            if time.monotonic() - swept >= SWEEP_SECONDS:
                await self.sweep()
                swept = time.monotonic()
            try:
                job = await self.queue.claim(self.name)
            except RedisError:
                log.exception("queue unavailable, retrying")
                await asyncio.sleep(RETRY_SECONDS)
                continue
            if job is None:
                continue
            await self.process(job)

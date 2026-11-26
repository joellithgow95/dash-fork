"""Consumes `dash:jobs`.

`chat` jobs recall memories, run an agent turn, stream it and store new memories.
`resume` jobs continue a turn once a person has answered every approval it waited on.
`update` jobs (from `dash scrape`) are ignored, flagged or stored as a memory.
`dream` jobs (from `dash dream`) fold recent conversations into the `wiki` hub.
`artifact_write` jobs execute git-backed artifact writes queued by `dash-api`.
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
from pydantic_ai.models import Model
from redis.exceptions import RedisError

from dash.agent import Delta, Turn, history
from dash.agent.answers import answers
from dash.agent.deps import Approval, TurnDeps
from dash.agent.engine import OnDelta
from dash.agent.sandbox import CommandResult
from dash.agent.workspace import (
    CLEANUP_BATCH,
    CLEANUP_SESSION,
    DEFAULT_PROFILE,
    REMOVED_MARK,
    Profile,
    remove_sessions_script,
    session_ids,
    sessions_script,
)
from dash.artifacts import ARTIFACT_HINT, ArtifactKind
from dash.artifacts.git import ArtifactGitError
from dash.artifacts.models import render_artifacts
from dash.artifacts.service import ArtifactService
from dash.catalog import Catalog
from dash.config import DEFAULT_TURN_TIMEOUT_SECONDS
from dash.db import Store
from dash.files import FilesError
from dash.inbox import APPROVAL, APPROVAL_HOURS, MESSAGE
from dash.inbox.db import InboxStore
from dash.memory import (
    DUPLICATE_DISTANCE,
    RELEVANT_DISTANCE,
    Embedder,
    Extractor,
    system_prompt,
)
from dash.modes import DEFAULT_MODE, PLAN_HINT, Mode, effective_mode
from dash.origin import Origin
from dash.queue import UPDATE, Job, Queue
from dash.router import Action, route
from dash.sources.common import Item
from dash.wiki import (
    DREAM_INSTRUCTIONS,
    DREAM_PROFILE,
    DREAM_TASK,
    DREAM_TITLE,
    DREAM_TOOLS,
    WIKI_HINT,
    Wiki,
    render_notes,
    render_transcripts,
)

log = logging.getLogger(__name__)

FLUSH_CHARS = 48
FLAGGED = "flagged"
RETRY_SECONDS = 2
LEASE_RENEW_SECONDS = 30
SLOW_JOB_SECONDS = 5 * 60
TIMEOUT_MESSAGE = "The job timed out."
STOP_POLL_SECONDS = 0.5
SWEEP_SECONDS = 60
RECONCILE_SECONDS = 60 * 60
DREAM_LOOKBACK_DAYS = 7
DREAM_CONVERSATIONS = 100
DREAM_MEMORIES = 500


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
        model: Model | str | None = None,
    ) -> Turn: ...


class Reviewer(Protocol):
    async def post(self, repo: str, number: int, head_sha: str, body: str) -> str: ...


class SandboxRunner(Protocol):
    async def run(self, command: str, *, session: str, profile: Profile) -> CommandResult: ...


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
        wiki: Wiki | None = None,
        dream_agent: AgentRunner | None = None,
        catalog: Catalog | None = None,
        models: Mapping[str, Model | str] | None = None,
        allow_skip: bool = True,
        sandbox: SandboxRunner | None = None,
        artifacts: ArtifactService | None = None,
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
        self.wiki = wiki
        self.dream_agent = dream_agent
        self.catalog = catalog or Catalog()
        self.models = models or {}
        self.allow_skip = allow_skip
        self.sandbox = sandbox
        self.artifacts = artifacts
        self.turn_timeout_seconds = turn_timeout_seconds
        self.reconciled_at: datetime | None = None
        self.wiki_seeded = self.wiki is None
        self.artifacts_seeded = self.artifacts is None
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
        data = (
            {"conversation_id": job.conversation_id, **job.data}
            if job.conversation_id
            else job.data
        )
        await self.store.add_timeline(job.job_id, job.kind, data)
        source_route = (
            await self.store.source_route(str(job.data.get("source", "")))
            if job.kind == UPDATE
            else None
        )
        decision = route(job, source_route)
        await self.store.set_decision(job.job_id, decision)
        if decision.action == Action.REVIEW:
            await self.handle_review(job)
        elif decision.action == Action.RESUME:
            await self.handle_resume(job)
        elif decision.action == Action.DREAM:
            await self.handle_dream(job)
        elif decision.action == Action.ARTIFACT_WRITE:
            await self.handle_artifact_write(job)
        elif decision.action == Action.CHAT:
            await self.handle_chat(job)
        else:
            await self.handle_update(job, decision.action)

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

    async def handle_update(self, job: Job, action: Action) -> None:
        if action == Action.IGNORE:
            await self.queue.emit(job.job_id, "done", stored=False)
            return
        item = Item.from_dict(job.data)
        text = item.text()
        embedding = await self.embedder.embed(text)
        nearest = await self.store.search_memories(embedding, 1)
        if nearest and nearest[0][1] < DUPLICATE_DISTANCE:
            await self.queue.emit(job.job_id, "done", stored=False)
            return
        source_kind = item.source.split(":", 1)[0]
        tags = [source_kind, item.source, *([FLAGGED] if action == Action.FLAG else [])]
        await self.store.add_memory(text, embedding, source="scrape", tags=tags)
        await self.queue.emit(job.job_id, "done", stored=True)
        log.info("stored update from %s: %s", item.source, item.title)

    async def handle_artifact_write(self, job: Job) -> None:
        """Execute an API-queued git write on the `artifacts` hub and emit its outcome."""
        if self.artifacts is None:
            await self.queue.emit(
                job.job_id, "error", status=503, message="Artifact writes need a sandbox."
            )
            return
        action = str(job.data.get("action", ""))
        try:
            if action == "create":
                raw_conv = job.data.get("conversation_id")
                conv_id = uuid.UUID(raw_conv) if raw_conv else None
                row, rev, version = await self.artifacts.create_inline(
                    title=str(job.data["title"]),
                    content=str(job.data["content"]),
                    kind=ArtifactKind(str(job.data.get("kind", ArtifactKind.MARKDOWN.value))),
                    language=job.data.get("language"),
                    summary=str(job.data.get("summary", "")),
                    conversation_id=conv_id,
                )
                await self.queue.emit(
                    job.job_id,
                    "artifact",
                    action="created",
                    artifact_kind=row.kind,
                    id=row.id,
                    title=row.title,
                    version=version,
                )
                await self.queue.emit(
                    job.job_id, "done", artifact_id=row.id, rev=rev, version=version
                )
                return
            if action == "update":
                updated = await self.artifacts.update_inline(
                    str(job.data["artifact_id"]),
                    content=str(job.data["content"]),
                    summary=str(job.data.get("summary", "")),
                    title=job.data.get("title"),
                )
                if updated is None:
                    await self.queue.emit(
                        job.job_id, "error", status=404, message="No such artifact."
                    )
                    return
                row, rev, version = updated
                await self.queue.emit(
                    job.job_id,
                    "artifact",
                    action="updated",
                    artifact_kind=row.kind,
                    id=row.id,
                    title=row.title,
                    version=version,
                )
                await self.queue.emit(
                    job.job_id, "done", artifact_id=row.id, rev=rev, version=version
                )
                return
            if action == "rollback":
                restored = await self.artifacts.rollback(
                    str(job.data["artifact_id"]), int(job.data["version"])
                )
                if restored is None:
                    await self.queue.emit(
                        job.job_id, "error", status=404, message="No such artifact or version."
                    )
                    return
                row, rev, version = restored
                await self.queue.emit(
                    job.job_id,
                    "artifact",
                    action="updated",
                    artifact_kind=row.kind,
                    id=row.id,
                    title=row.title,
                    version=version,
                )
                await self.queue.emit(
                    job.job_id, "done", artifact_id=row.id, rev=rev, version=version
                )
                return
            if action == "delete":
                deleted = await self.artifacts.delete(str(job.data["artifact_id"]))
                if not deleted:
                    await self.queue.emit(
                        job.job_id, "error", status=404, message="No such artifact."
                    )
                    return
                await self.queue.emit(job.job_id, "done", deleted=True)
                return
            await self.queue.emit(
                job.job_id, "error", status=400, message=f"Unknown artifact action: {action!r}."
            )
        except (ArtifactGitError, FilesError, ValueError) as ex:
            status = 413 if "too large" in str(ex).lower() else 422
            await self.queue.emit(job.job_id, "error", status=status, message=str(ex))

    def chat_instructions(
        self,
        memories: list[str],
        mode: Mode = DEFAULT_MODE,
        *,
        artifacts: str | None = None,
    ) -> str | None:
        """Return a turn's instructions: memories, wiki, catalog, artifacts and mode."""
        parts = [
            system_prompt(memories),
            WIKI_HINT if self.wiki else None,
            self.catalog.index(),
            artifacts,
            PLAN_HINT if mode == Mode.PLAN else None,
        ]
        return "\n\n".join(part for part in parts if part) or None

    async def artifact_hint(self, conversation_id: uuid.UUID) -> str | None:
        """Return what a turn is told about artifacts and any already stored in this thread."""
        if self.artifacts is None:
            return None
        listed = render_artifacts(
            list(await self.artifacts.store.list(conversation_id=conversation_id))
        )
        return "\n\n".join(part for part in (ARTIFACT_HINT, listed) if part)

    async def handle_dream(self, job: Job) -> None:
        """Fold recent conversations and memories into a writable `wiki` clone and publish."""
        if self.wiki is None or self.dream_agent is None:
            await self.queue.emit(job.job_id, "error", message="The wiki is off.")
            await self.queue.finish_dream(None)
            return
        now = datetime.now(UTC)
        since = await self.queue.dream_since() or now - timedelta(days=DREAM_LOOKBACK_DAYS)
        recent = [
            c
            for c in await self.store.conversations(DREAM_CONVERSATIONS)
            if c.updated_at > since and not c.title.startswith(DREAM_TITLE)
        ]
        new_memories = await self.store.memories_since(since, DREAM_MEMORIES)
        if not recent and not new_memories:
            await self.queue.emit(job.job_id, "done", skipped=True)
            await self.queue.finish_dream(now)
            return
        transcripts = render_transcripts(
            [
                (c.title, str(c.id), [(m.role, m.content) for m in await self.store.messages(c.id)])
                for c in sorted(recent, key=lambda c: c.updated_at, reverse=True)
            ]
        )
        notes = render_notes([(m.id, m.source, m.created_at, m.content) for m in new_memories])
        await self.wiki.ensure()
        dream = await self.store.create_conversation(
            f"{DREAM_TITLE} {now:%Y-%m-%d %H:%M}", origin=Origin.DREAM
        )
        await self.wiki.prepare_dream(str(dream.id))
        task = DREAM_TASK.format(today=f"{now:%Y-%m-%d}", transcripts=transcripts, notes=notes)
        await self.store.add_message(dream.id, "user", task)
        ended = await self.run_turn(
            job,
            dream.id,
            history.seed([]),
            task,
            instructions=DREAM_INSTRUCTIONS,
            profile=DREAM_PROFILE,
        )
        if ended is None or ended[1].stopped or ended[1].waiting:
            await self.queue.finish_dream(None)
            return
        await self.report_dream(self.wiki, job, dream.id, len(recent), len(new_memories), now)

    async def report_dream(
        self,
        wiki: Wiki,
        job: Job,
        conversation_id: uuid.UUID,
        read_convs: int,
        read_mems: int,
        now: datetime,
    ) -> None:
        """Publish the dream's wiki clone, leave an inbox note and advance `dream_since` on push."""
        sources = " and ".join(
            part
            for part in (
                f"{read_convs} conversations" if read_convs else "",
                f"{read_mems} memories" if read_mems else "",
            )
            if part
        )
        try:
            outcome = await wiki.publish_dream(
                str(conversation_id), f"dream {now:%Y-%m-%d %H:%M}: {sources}"
            )
        except RuntimeError:
            log.exception("wiki publish failed")
            await self.queue.finish_dream(None)
            return
        await self.queue.finish_dream(now if outcome.pushed else None)
        if not outcome.stat and not outcome.conflicts and not outcome.problems:
            return
        sections = [
            outcome.stat,
            (
                "Conflicts:\n" + "\n".join(f"- {name}" for name in outcome.conflicts)
                if outcome.conflicts
                else ""
            ),
            (
                "Problems:\n" + "\n".join(f"- {p}" for p in outcome.problems)
                if outcome.problems
                else ""
            ),
        ]
        body = "\n\n".join(part for part in sections if part)
        if outcome.conflicts:
            title = "Dream: wiki publish conflicted"
        elif outcome.stat:
            title = f"Dream: updated the wiki from {sources}"
        else:
            title = "Dream: no changes"
        await self.inbox.add(
            kind=MESSAGE,
            title=title,
            body=body,
            data={"conflicts": outcome.conflicts, "problems": outcome.problems},
            conversation_id=conversation_id,
            job_id=job.job_id,
        )

    async def conversation(
        self, conversation_id: uuid.UUID, earlier: list[tuple[str, str]]
    ) -> Conversation:
        """Return the stored turn history, or one seeded from the given earlier messages."""
        stored = await self.store.turn_history(conversation_id)
        return history.load(stored) if stored else history.seed(earlier)

    async def answers(
        self, conversation_id: uuid.UUID, conversation: Conversation, *, supersede: bool
    ) -> DeferredToolResults | None:
        """Return the decisions on the calls the conversation waits on, if it waits on any."""
        pending = conversation.deferred_tool_requests
        if pending is None or not pending.approvals:
            return None
        if supersede:
            await self.inbox.supersede(conversation_id)
        return answers(pending, await self.inbox.conversation_approvals(conversation_id))

    async def turn_model(self, conversation_id: uuid.UUID, *, dreaming: bool) -> Model | str | None:
        """Return the model a turn runs on: the conversation's, or None for the default."""
        if dreaming:
            return None
        conversation = await self.store.conversation(conversation_id)
        return self.models.get(conversation.model) if conversation and conversation.model else None

    async def turn_mode(self, conversation_id: uuid.UUID, *, dreaming: bool) -> Mode:
        """Return the mode a turn starts under: the conversation's, and the default for a dream."""
        conversation = None if dreaming else await self.store.conversation(conversation_id)
        stored = Mode(conversation.mode) if conversation else DEFAULT_MODE
        return effective_mode(stored, allow_skip=self.allow_skip)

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
        instructions: str | None = None,
        profile: str = DEFAULT_PROFILE,
    ) -> tuple[str, Turn] | None:
        """Run, stream and store a turn. Return its reply and how it ended, or None if it failed."""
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
        dreaming = profile == DREAM_PROFILE
        mode = await self.turn_mode(conversation_id, dreaming=dreaming)
        model = await self.turn_model(conversation_id, dreaming=dreaming)
        artifact_notes = None if dreaming else await self.artifact_hint(conversation_id)

        async def emit_event(kind: str, data: dict[str, Any]) -> None:
            await emit(kind, **data)

        deps = TurnDeps(
            conversation_id,
            job.job_id,
            approved=(
                approved + tuple(Approval(tool, {}) for tool in DREAM_TOOLS)
                if dreaming
                else approved
            ),
            mode=mode,
            profile=profile,
            tools=DREAM_TOOLS if dreaming else None,
            on_event=emit_event,
        )
        cancel = CancellationToken()
        watcher = asyncio.create_task(self.watch_stop(job.job_id, cancel))
        try:
            turn = await (self.dream_agent if dreaming and self.dream_agent else self.agent).run(
                conversation,
                prompt,
                deps=deps,
                instructions=instructions
                or self.chat_instructions(memories or [], mode, artifacts=artifact_notes),
                on_delta=on_delta,
                cancel=cancel,
                answers=decided,
                model=model,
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
                    **({"audit": call.audit.model_dump(mode="json")} if call.audit else {}),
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

    async def seed_builtin_hubs(self) -> None:
        """Idempotently seed the built-in `wiki` and `artifacts` bare hubs until both succeed."""
        if self.wiki is not None and not self.wiki_seeded:
            try:
                await self.wiki.ensure()
                self.wiki_seeded = True
            except Exception:
                log.exception("wiki hub seed failed; will retry on sweep")
        if self.artifacts is not None and not self.artifacts_seeded:
            try:
                await self.artifacts.writer.ensure_hub()
                self.artifacts_seeded = True
            except Exception:
                log.exception("artifacts hub seed failed; will retry on sweep")

    async def sweep(self, now: datetime | None = None) -> None:
        """Retry built-in hub seeding, expire stale approvals, clean workspaces and prune."""
        now = now or datetime.now(UTC)
        if not (self.wiki_seeded and self.artifacts_seeded):
            await self.seed_builtin_hubs()
        await self.expire_approvals(now)
        await self.reconcile_sessions(now)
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

    async def reconcile_sessions(self, now: datetime) -> None:
        """Delete the sandbox directories of deleted conversations, at most once an hour."""
        if self.sandbox is None:
            return
        if self.reconciled_at and now - self.reconciled_at < timedelta(seconds=RECONCILE_SECONDS):
            return
        self.reconciled_at = now
        try:
            removed = await self.remove_orphan_sessions(self.sandbox)
        except Exception:
            log.exception("workspace cleanup failed")
            return
        if removed:
            log.info("removed %d workspaces of deleted conversations", removed)

    async def remove_orphan_sessions(self, sandbox: SandboxRunner) -> int:
        """Delete up to a batch of old session directories with no conversation, and count them."""
        listing = await self.sandbox_sh(sandbox, sessions_script())
        found = session_ids(listing.output)
        alive = await self.store.existing_conversations(found)
        orphans = [session for session in found if session not in alive][:CLEANUP_BATCH]
        if not orphans:
            return 0
        removal = await self.sandbox_sh(sandbox, remove_sessions_script(orphans))
        return removal.output.count(f"{REMOVED_MARK} ")

    @staticmethod
    async def sandbox_sh(sandbox: SandboxRunner, command: str) -> CommandResult:
        """Run the command in the sandbox and raise RuntimeError if it fails."""
        result = await sandbox.run(command, session=CLEANUP_SESSION, profile=Profile(github=False))
        if result.exit_code != 0:
            raise RuntimeError(f"cleanup failed ({result.exit_code}): {result.output[-500:]}")
        return result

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
        await self.seed_builtin_hubs()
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

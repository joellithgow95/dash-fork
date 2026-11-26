"""Consumes `dash:jobs`.

`chat` jobs recall memories, run an agent turn, stream it and store new memories.
`resume` jobs continue a turn once a person has answered every approval it waited on.
`update` jobs (from `dash scrape`) are ignored, flagged or stored as a memory.
`dream` jobs (from `dash dream`) fold recent conversations into the `wiki` hub.
`routine` jobs (from the sweep) run a routine's workflow as a new conversation.
`workflow` jobs (from Run now) run a workflow in the conversation the API opened for it.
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

from dash import telemetry
from dash.agent import Delta, Turn, history
from dash.agent.answers import answers
from dash.agent.deps import Approval, TurnDeps
from dash.agent.engine import OnDelta
from dash.agent.hubs import Workspaces
from dash.agent.policy import RUN_WITHHELD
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
from dash.db import Store, ThreadTask, Workflow
from dash.files import FilesError
from dash.inbox import APPROVAL, APPROVAL_HOURS, MESSAGE, OPEN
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
from dash.queue import CHAT, RESUME, ROUTINE, UPDATE, WORKFLOW, Job, Queue
from dash.router import Action, route
from dash.routines.db import RoutineStore
from dash.sources.common import Item
from dash.threads import DEFAULT_IDLE_DAYS, THREAD_HINT, ResolvedBy, Status, TaskStatus
from dash.threads.db import TaskStore
from dash.threads.models import is_open, render_tasks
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
from dash.workflows import StepKind
from dash.workflows.db import WorkflowStore
from dash.workflows.models import Step
from dash.workflows.run import (
    first_message,
    open_run,
    run_hint,
    script_command,
    script_report,
    step_prompt,
    steps_of,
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
RUN_SCRIPT = "run_script"
NO_SANDBOX = "There is no sandbox to run it in."

UNATTENDED = frozenset({Origin.WORKFLOW, Origin.ROUTINE})
STARTED_RUNS = frozenset({Origin.WORKFLOW, Origin.REVIEW, Origin.ROUTINE})


def step_at(workflow: Workflow | None, task: ThreadTask, index: int) -> Step:
    """Return the step a fixed task stands for, or one built from its title if it changed."""
    steps = [] if workflow is None else steps_of(workflow)
    if index < len(steps) and steps[index].title == task.title:
        return steps[index]
    return Step(title=task.title)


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
        workflows: WorkflowStore | None = None,
        routines: RoutineStore | None = None,
        sandbox: SandboxRunner | None = None,
        tasks: TaskStore | None = None,
        artifacts: ArtifactService | None = None,
        thread_idle_days: int = DEFAULT_IDLE_DAYS,
        turn_timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
        workspaces: Workspaces | None = None,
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
        self.workflows = workflows
        self.routines = routines
        self.sandbox = sandbox
        self.tasks = tasks
        self.artifacts = artifacts
        self.thread_idle_days = thread_idle_days
        self.turn_timeout_seconds = turn_timeout_seconds
        self.workspaces = workspaces
        self.deadline: asyncio.Timeout | None = None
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
        elif decision.action == Action.ROUTINE:
            await self.handle_routine(job)
        elif decision.action == Action.WORKFLOW:
            await self.handle_workflow(job)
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
        run: Workflow | None = None,
        thread: str | None = None,
        artifacts: str | None = None,
    ) -> str | None:
        """Return a turn's instructions: memories, wiki, catalog, thread, artifacts and mode."""
        parts = [
            system_prompt(memories),
            WIKI_HINT if self.wiki else None,
            self.catalog.index(),
            thread,
            artifacts,
            PLAN_HINT if mode == Mode.PLAN else None,
            None if run is None else run_hint(run),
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

    async def thread_hint(self, conversation_id: uuid.UUID) -> str | None:
        """Return what a turn is told about its thread and its task list, or None without tasks."""
        if self.tasks is None:
            return None
        listed = render_tasks(list(await self.tasks.tasks(conversation_id)))
        return "\n\n".join(part for part in (THREAD_HINT, listed) if part)

    async def settle(self, conversation_id: uuid.UUID, turn: Turn) -> None:
        """Resolve the thread if the turn finished its work, and keep it open if the turn waits."""
        conversation = await self.store.conversation(conversation_id)
        if conversation is None:
            return
        if turn.waiting:
            if conversation.status != Status.OPEN:
                await self.store.reopen_conversation(conversation_id)
            return
        if turn.stopped or self.tasks is None or conversation.status != Status.OPEN:
            return
        tasks = await self.tasks.tasks(conversation_id)
        if any(is_open(task) for task in tasks):
            return
        if conversation.origin != Origin.CHAT:
            await self.store.resolve_conversation(conversation_id, ResolvedBy.RUN)
        elif tasks:
            await self.store.resolve_conversation(conversation_id, ResolvedBy.TASKS)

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
        stepped = bool(await self.fixed_tasks(conversation_id))
        ended = await self.run_turn(
            job, conversation_id, conversation, None, decided=decided, finish=not stepped
        )
        run = await self.run_of(conversation_id)
        if stepped:
            await self.continue_walk(job, run, conversation_id, ended)

    async def run_of(self, conversation_id: uuid.UUID) -> Workflow | None:
        """Return the workflow of an unattended run, if the conversation is one and it exists."""
        conversation = await self.store.conversation(conversation_id)
        if (
            self.workflows is None
            or conversation is None
            or conversation.workflow_id is None
            or conversation.origin not in UNATTENDED
        ):
            return None
        return await self.workflows.get(conversation.workflow_id)

    async def handle_routine(self, job: Job) -> None:
        """Run a routine's workflow as a new conversation, unless it already ran or is going."""
        routine = await self.routines.get(int(job.data["routine_id"])) if self.routines else None
        workflow = (
            await self.workflows.get(routine.workflow_id)
            if self.workflows and routine and routine.workflow_id is not None
            else None
        )
        if self.routines is None or routine is None or workflow is None:
            await self.queue.emit(job.job_id, "error", message="That routine does not exist.")
            return
        conversation_id = uuid.UUID(job.conversation_id)
        if any(m.role == "assistant" for m in await self.store.messages(conversation_id)):
            await self.queue.emit(job.job_id, "done", duplicate=True)
            return
        if not await self.routines.begin_run(routine.id, job.job_id, datetime.now(UTC)):
            log.info("skipped a fire of routine %s: its previous run is going", routine.id)
            await self.queue.emit(job.job_id, "done", skipped=True)
            return
        try:
            if await self.store.conversation(conversation_id) is None:
                await self.open(workflow, conversation_id, Origin.ROUTINE, trigger_id=routine.id)
            await self.start_walk(job, workflow, conversation_id)
        except Exception as ex:
            await self.leave_run_failure(job, workflow, conversation_id, str(ex))
            raise
        finally:
            await self.routines.end_run(routine.id, job.job_id)

    async def handle_workflow(self, job: Job) -> None:
        """Run a workflow someone started by hand, in the thread the API opened for it."""
        workflow = (
            await self.workflows.get(int(job.data["workflow_id"])) if self.workflows else None
        )
        if workflow is None:
            await self.queue.emit(job.job_id, "error", message="That workflow does not exist.")
            return
        conversation_id = uuid.UUID(job.conversation_id)
        if any(m.role == "assistant" for m in await self.store.messages(conversation_id)):
            await self.queue.emit(job.job_id, "done", duplicate=True)
            return
        try:
            if await self.store.conversation(conversation_id) is None:
                await self.open(workflow, conversation_id, Origin.WORKFLOW)
            await self.start_walk(job, workflow, conversation_id)
        except Exception as ex:
            await self.leave_run_failure(job, workflow, conversation_id, str(ex))
            raise

    async def open(
        self,
        workflow: Workflow,
        conversation_id: uuid.UUID,
        origin: Origin,
        trigger_id: int | None = None,
    ) -> None:
        """Open the thread of a run of the workflow, with its settings, first message and steps."""
        await open_run(
            self.store,
            self.tasks,
            workflow,
            conversation_id=conversation_id,
            origin=origin,
            message=first_message(workflow),
            models=self.models.keys(),
            catalog=self.catalog,
            trigger_id=trigger_id,
        )

    async def fixed_tasks(self, conversation_id: uuid.UUID) -> list[ThreadTask]:
        """Return the thread's fixed tasks, which are the steps of the workflow that started it."""
        if self.tasks is None:
            return []
        return [task for task in await self.tasks.tasks(conversation_id) if task.fixed]

    async def start_walk(
        self, job: Job, workflow: Workflow, conversation_id: uuid.UUID
    ) -> tuple[str, Turn] | None:
        """Run a new run's first turn on its first message, then the rest of its steps."""
        messages = await self.store.messages(conversation_id)
        prompt = messages[0].content if messages else first_message(workflow)
        if not await self.fixed_tasks(conversation_id):
            return await self.run_turn(
                job, conversation_id, history.seed([]), prompt, memories=await self.recall(prompt)
            )
        return await self.walk(job, workflow, conversation_id, prompt)

    async def continue_walk(
        self,
        job: Job,
        workflow: Workflow | None,
        conversation_id: uuid.UUID,
        ended: tuple[str, Turn] | None,
    ) -> tuple[str, Turn] | None:
        """Finish the step a resumed turn was on, then walk the rest of the steps."""
        if ended is None:
            return None
        if ended[1].stopped or ended[1].waiting:
            await self.end_job(job, conversation_id, ended[1])
            return ended
        await self.finish_step(conversation_id)
        return await self.walk(job, workflow, conversation_id, None, ended)

    async def finish_step(self, conversation_id: uuid.UUID) -> None:
        """Mark the step the walk was on as done."""
        if self.tasks is None:
            return
        for task in await self.fixed_tasks(conversation_id):
            if task.status == TaskStatus.IN_PROGRESS:
                await self.tasks.set_status(conversation_id, task.id, TaskStatus.DONE)
                return

    async def walk(
        self,
        job: Job,
        workflow: Workflow | None,
        conversation_id: uuid.UUID,
        prompt: str | None,
        ended: tuple[str, Turn] | None = None,
    ) -> tuple[str, Turn] | None:
        """Run each open step in order, a turn or a script, and end the job when the walk stops."""
        while self.tasks is not None:
            fixed = await self.fixed_tasks(conversation_id)
            index, task = next(((i, t) for i, t in enumerate(fixed) if is_open(t)), (0, None))
            if task is None:
                break
            step = step_at(workflow, task, index)
            await self.tasks.set_status(conversation_id, task.id, TaskStatus.IN_PROGRESS)
            self.extend_deadline()
            if step.kind == StepKind.SCRIPT:
                ended = await self.run_script(job, conversation_id, index + 1, len(fixed), step)
                if ended is None:
                    return None
                await self.tasks.set_status(conversation_id, task.id, TaskStatus.DONE)
                continue
            if prompt is None or index > 0:
                own = step_prompt(index + 1, len(fixed), step)
                await self.store.add_message(conversation_id, "user", own)
                prompt = own if prompt is None else f"{prompt}\n\n{own}"
            stored = await self.store.turn_history(conversation_id)
            ended = await self.run_turn(
                job,
                conversation_id,
                history.load(stored) if stored else history.seed([]),
                prompt,
                memories=await self.recall(prompt),
                finish=False,
            )
            prompt = None
            if ended is None:
                return None
            if ended[1].stopped or ended[1].waiting:
                await self.end_job(job, conversation_id, ended[1])
                return ended
            await self.tasks.set_status(conversation_id, task.id, TaskStatus.DONE)
        if ended is None:
            await self.queue.emit(job.job_id, "done", skipped=True)
            return None
        await self.settle(conversation_id, ended[1])
        await self.end_job(job, conversation_id, ended[1])
        return ended

    async def run_script(
        self, job: Job, conversation_id: uuid.UUID, number: int, total: int, step: Step
    ) -> tuple[str, Turn] | None:
        """Run a script step in the run's workspace and record it like a turn's reply."""
        heading = step_prompt(number, total, step)
        await self.store.add_message(conversation_id, "user", heading)
        label = f"{step.path} @ {(step.commit or '')[:7]}"
        if self.workspaces is None:
            return await self.fail_script(job, conversation_id, step, NO_SANDBOX)
        profile = await self.workspaces.profile(DEFAULT_PROFILE, conversation_id)
        result = await self.workspaces.sandbox.run(
            script_command(step), session=str(conversation_id), profile=profile
        )
        report = script_report(step, result.exit_code, result.output)
        status = "completed" if result.exit_code == 0 else "failed"
        event = {"tool": RUN_SCRIPT, "label": label, "status": status}
        await self.queue.emit(job.job_id, "tool", **event)
        await self.store.add_message(
            conversation_id, "assistant", report, [{"kind": "tool", **event}]
        )
        stored = await self.store.turn_history(conversation_id)
        conversation = history.extend(
            history.load(stored) if stored else history.seed([]),
            [("user", heading), ("assistant", report)],
        )
        await self.store.save_turn_history(conversation_id, history.dump(conversation))
        if result.exit_code != 0:
            return await self.fail_script(job, conversation_id, step, report)
        return report, Turn(conversation=conversation)

    async def fail_script(self, job: Job, conversation_id: uuid.UUID, step: Step, why: str) -> None:
        """End the job because a script step failed, and tell the inbox for an unattended run."""
        await self.queue.emit(job.job_id, "error", message=f"script {step.path}: {why}")
        run = await self.run_of(conversation_id)
        if run is not None:
            await self.leave_run_failure(job, run, conversation_id, why)

    def extend_deadline(self) -> None:
        """Give the running job a full timeout from now, so each step has the whole of one."""
        if self.deadline is not None:
            self.deadline.reschedule(asyncio.get_running_loop().time() + self.turn_timeout_seconds)

    async def end_job(self, job: Job, conversation_id: uuid.UUID, turn: Turn) -> None:
        """End a job whose last turn ran with `finish` off, as `run_turn` ends one."""
        finished: dict[str, Any] = {}
        messages = await self.store.messages(conversation_id)
        if messages and messages[-1].role == "assistant":
            finished["message_id"] = messages[-1].id
        if turn.stopped:
            finished["stopped"] = True
        awaiting = [
            item.id for item in await self.inbox.turn_approvals(job.job_id) if item.status == OPEN
        ]
        if awaiting:
            finished["awaiting"] = awaiting
        await self.queue.emit(job.job_id, "done", **finished)

    async def leave_run_failure(
        self, job: Job, workflow: Workflow, conversation_id: uuid.UUID, error: str
    ) -> None:
        """Leave a message in the inbox that the run failed, and why."""
        await self.inbox.add(
            kind=MESSAGE,
            title=f"Run failed: {workflow.name}",
            body=error,
            data={"error": error, "workflow_id": workflow.id},
            conversation_id=conversation_id,
            job_id=job.job_id,
        )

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
        conversation = history.identify(conversation, conversation_id)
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
        row = await self.store.conversation(conversation_id)
        started = row is not None and row.origin in STARTED_RUNS
        unattended = None if dreaming or job.kind == CHAT else await self.run_of(conversation_id)
        thread = None if dreaming else await self.thread_hint(conversation_id)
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
            withheld=RUN_WITHHELD if started else frozenset(),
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
                or self.chat_instructions(
                    memories or [], mode, run=unattended, thread=thread, artifacts=artifact_notes
                ),
                on_delta=on_delta,
                cancel=cancel,
                answers=decided,
                model=model,
            )
        except Exception as ex:
            log.exception("agent turn failed")
            await self.queue.emit(job.job_id, "error", message=f"agent: {ex}")
            if unattended is not None:
                await self.leave_run_failure(job, unattended, conversation_id, f"agent: {ex}")
            return None
        finally:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
        await flush("reasoning")
        await flush("text")

        awaiting: list[int] = []
        traceparent = telemetry.traceparent()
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
                    **({telemetry.TRACEPARENT: traceparent} if traceparent else {}),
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
        await self.settle(conversation_id, turn)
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
        """Seed pending hubs, expire approvals, fire routines, resolve threads and prune."""
        now = now or datetime.now(UTC)
        if not (self.wiki_seeded and self.artifacts_seeded):
            await self.seed_builtin_hubs()
        await self.expire_approvals(now)
        await self.fire_routines(now)
        await self.resolve_idle_threads(now)
        await self.reconcile_sessions(now)
        await self.prune_consumers()

    async def resolve_idle_threads(self, now: datetime) -> None:
        """Resolve open threads nobody has touched for the idle window."""
        if self.thread_idle_days <= 0:
            return
        try:
            resolved = await self.store.resolve_idle_conversations(
                now - timedelta(days=self.thread_idle_days)
            )
        except Exception:
            log.exception("resolving idle threads failed")
            return
        if resolved:
            log.info("resolved %d idle threads", resolved)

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

    async def fire_routines(self, now: datetime) -> None:
        """Claim the routines due at the given time and queue a job for each."""
        if self.routines is None:
            return
        try:
            fires = await self.routines.claim_due(now)
            queued = [await self.queue.enqueue_routine(fire) for fire in fires]
        except Exception:
            log.exception("routine claim failed")
            return
        if fires:
            log.info(
                "fired %d routines, %d new", len(fires), sum(job is not None for job in queued)
            )

    async def renew_lease(self, job: Job) -> None:
        """Keep the job's pending entry fresh so no other worker claims it."""
        while True:
            await asyncio.sleep(LEASE_RENEW_SECONDS)
            try:
                await self.queue.renew(self.name, job)
            except RedisError:
                log.exception("lease renewal for job %s failed, retrying", job.job_id)

    async def time_out(self, job: Job) -> None:
        """End a job that ran past its deadline: tell the browser and, for a run, the inbox."""
        log.error("job %s timed out after %.0f s", job.job_id, self.turn_timeout_seconds)
        if not await self.queue.has_ended(job.job_id):
            await self.queue.emit(job.job_id, "error", message=TIMEOUT_MESSAGE)
        if job.kind not in (WORKFLOW, ROUTINE, RESUME):
            return
        conversation_id = uuid.UUID(job.conversation_id)
        run = await self.run_of(conversation_id)
        if run is not None:
            await self.leave_run_failure(job, run, conversation_id, TIMEOUT_MESSAGE)

    async def process(self, job: Job) -> None:
        """Run a job under a lease and a deadline, then ack it."""
        started = time.monotonic()
        lease = asyncio.create_task(self.renew_lease(job))
        deadline = asyncio.timeout(self.turn_timeout_seconds)
        self.deadline = deadline
        try:
            async with deadline:
                with telemetry.job_span(
                    job_id=job.job_id,
                    kind=job.kind,
                    conversation_id=job.conversation_id,
                    traceparent=job.traceparent,
                ):
                    await self.handle(job)
        except Exception as ex:
            if deadline.expired():
                await self.time_out(job)
            else:
                log.exception("job %s failed", job.job_id)
                await self.queue.emit(job.job_id, "error", message=str(ex))
        finally:
            self.deadline = None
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

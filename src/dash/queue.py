"""Redis streams job queue.

`dash:jobs` holds one entry per job, read by the `workers` consumer group. A job's
`kind` is `chat` (answer a conversation's last user turn), `update` (a
real-world item from `dash scrape` to remember) or `resume` (continue a turn
whose approvals were all answered).
Each job also gets its own `dash:events:<job>` stream. The worker appends deltas
there and the API replays it to the browser over SSE, so a page reload mid-reply
picks up from the start.
"""

import asyncio
import contextlib
import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, cast

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from dash import telemetry

JOBS = "dash:jobs"
GROUP = "workers"
EVENTS_TTL_SECONDS = 3600
# A running job's lease is renewed every 30 s, so one idle this long belongs to a dead worker.
CLAIM_IDLE_MS = 2 * 60 * 1000
# Live workers poll every 5 s, so a consumer idle this long is gone.
LIVE_WORKER_IDLE_MS = 60 * 1000
STALE_CONSUMER_IDLE_MS = 60 * 60 * 1000
UNFINISHED_SCAN = 200
SOCKET_TIMEOUT_SECONDS = 30
# How long `dash scrape` remembers an item it already enqueued.
SEEN_TTL_SECONDS = 30 * 24 * 3600
ENDING_EVENTS = ("done", "error")
CHAT = "chat"
UPDATE = "update"
REVIEW = "review"
RESUME = "resume"
DREAM = "dream"
WORKFLOW = "workflow"
ROUTINE = "routine"
ARTIFACT_WRITE = "artifact_write"
ROUTINE_NAMESPACE = uuid.UUID("5f0c2f4e-6a0b-4d0e-9a5e-0d4d6f1c7a11")
DREAM_QUEUED = "dash:dream:queued"
DREAM_LAST = "dash:dream:last"
DREAM_QUEUED_SECONDS = 3600
ARTIFACT_WRITE_WAIT_SECONDS = 30.0


def events_key(job_id: str) -> str:
    return f"dash:events:{job_id}"


def stop_key(job_id: str) -> str:
    return f"dash:stop:{job_id}"


def resumed_key(turn_job_id: str) -> str:
    return f"dash:resumed:{turn_job_id}"


class Keyed(Protocol):
    @property
    def source(self) -> str: ...
    @property
    def key(self) -> str: ...


def seen_key(item: Keyed) -> str:
    digest = hashlib.sha256(f"{item.source}\0{item.key}".encode()).hexdigest()
    return f"dash:seen:{digest}"


@dataclass(frozen=True)
class RoutineFire:
    """One scheduled start of a routine. The same routine and time always give the same ids."""

    due_at: datetime
    routine_id: int

    @property
    def source(self) -> str:
        """Return the namespace the seen-key check uses for fires."""
        return ROUTINE

    @property
    def key(self) -> str:
        """Return what tells this fire from any other."""
        return f"{self.routine_id}@{self.due_at.isoformat()}"

    @property
    def job_id(self) -> str:
        """Return the id of the job that runs this fire, which is safe in a URL."""
        return hashlib.sha256(self.key.encode()).hexdigest()[:32]

    @property
    def conversation_id(self) -> str:
        """Return the id of the conversation this fire's run uses."""
        return str(uuid.uuid5(ROUTINE_NAMESPACE, self.job_id))


@dataclass(frozen=True)
class Job:
    entry_id: str
    job_id: str
    conversation_id: str = ""
    kind: str = CHAT
    data: dict[str, Any] = field(default_factory=dict[str, Any])
    traceparent: str = ""


class Queue:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    @classmethod
    def from_url(cls, url: str) -> "Queue":
        return cls(
            Redis.from_url(url, decode_responses=True, socket_timeout=SOCKET_TIMEOUT_SECONDS)  # pyright: ignore[reportUnknownMemberType]
        )

    async def close(self) -> None:
        await self.redis.aclose()

    async def publish(self, fields: dict[str, str], *, parent: str = "") -> None:
        """Add a job entry, carrying the trace context of the request that queued it."""
        with telemetry.publish_span(
            job_id=fields["job_id"],
            kind=fields["kind"],
            conversation_id=fields.get("conversation_id", ""),
            parent=parent,
        ) as traceparent:
            await self.redis.xadd(
                JOBS, {**fields, **({telemetry.TRACEPARENT: traceparent} if traceparent else {})}
            )

    async def enqueue(self, conversation_id: str) -> str:
        job_id = uuid.uuid4().hex
        await self.publish({"job_id": job_id, "kind": CHAT, "conversation_id": conversation_id})
        return job_id

    async def enqueue_update(self, item: dict[str, Any]) -> str:
        job_id = uuid.uuid4().hex
        await self.publish({"job_id": job_id, "kind": UPDATE, "data": json.dumps(item)})
        return job_id

    async def enqueue_review(self, conversation_id: str, target: dict[str, Any]) -> str:
        job_id = uuid.uuid4().hex
        await self.publish(
            {
                "job_id": job_id,
                "kind": REVIEW,
                "conversation_id": conversation_id,
                "data": json.dumps(target),
            }
        )
        return job_id

    async def enqueue_routine(self, fire: RoutineFire) -> str | None:
        """Queue the job for a routine's fire. Return None if this fire was already queued."""
        if not await self.mark_seen(fire):
            return None
        data = {"routine_id": fire.routine_id, "due_at": fire.due_at.isoformat()}
        await self.publish(
            {
                "job_id": fire.job_id,
                "kind": ROUTINE,
                "conversation_id": fire.conversation_id,
                "data": json.dumps(data),
            }
        )
        return fire.job_id

    async def enqueue_workflow(self, workflow_id: int, conversation_id: str) -> str:
        """Queue a run of a workflow, started by hand, in the given conversation."""
        job_id = uuid.uuid4().hex
        await self.publish(
            {
                "job_id": job_id,
                "kind": WORKFLOW,
                "conversation_id": conversation_id,
                "data": json.dumps({"workflow_id": workflow_id}),
            }
        )
        return job_id

    async def count_review(self, pr: str, head_sha: str) -> tuple[int, str | None]:
        """Return the PR's review round and the head SHA reviewed before it."""
        rounds = int(await self.redis.incr(f"dash:review:{pr}:rounds"))
        previous = cast("str | None", await self.redis.getset(f"dash:review:{pr}:sha", head_sha))
        await self.redis.expire(f"dash:review:{pr}:rounds", SEEN_TTL_SECONDS)
        await self.redis.expire(f"dash:review:{pr}:sha", SEEN_TTL_SECONDS)
        return rounds, previous

    async def enqueue_resume(
        self, turn_job_id: str, conversation_id: str, item_ids: list[int], *, parent: str = ""
    ) -> str | None:
        """Queue the one job that continues the given turn. Return None if it was already queued."""
        job_id = uuid.uuid4().hex
        if not await self.redis.set(resumed_key(turn_job_id), job_id, nx=True, ex=SEEN_TTL_SECONDS):
            return None
        data = json.dumps({"item_ids": item_ids})
        await self.publish(
            {"job_id": job_id, "kind": RESUME, "conversation_id": conversation_id, "data": data},
            parent=parent,
        )
        return job_id

    async def resume_job(self, turn_job_id: str) -> str | None:
        """Return the id of the job that continues the given turn, if one was queued."""
        return cast("str | None", await self.redis.get(resumed_key(turn_job_id)))

    async def enqueue_dream(self) -> str | None:
        """Queue a dream job. Return None if one is already waiting or running."""
        job_id = uuid.uuid4().hex
        if not await self.redis.set(DREAM_QUEUED, job_id, nx=True, ex=DREAM_QUEUED_SECONDS):
            return None
        await self.publish({"job_id": job_id, "kind": DREAM})
        return job_id

    async def dream_since(self) -> datetime | None:
        """Return when the last dream finished, if one has."""
        value = cast("str | None", await self.redis.get(DREAM_LAST))
        return datetime.fromisoformat(value) if value else None

    async def finish_dream(self, when: datetime | None) -> None:
        """Allow the next dream, and record `when` as the time its conversations were read up to."""
        if when is not None:
            await self.redis.set(DREAM_LAST, when.isoformat())
        await self.redis.delete(DREAM_QUEUED)

    async def enqueue_artifact_write(self, payload: dict[str, Any]) -> str:
        """Queue an artifact write job on the shared job stream and return its id."""
        job_id = uuid.uuid4().hex
        await self.publish({"job_id": job_id, "kind": ARTIFACT_WRITE, "data": json.dumps(payload)})
        return job_id

    async def wait_for_job(
        self, job_id: str, wait_seconds: float = ARTIFACT_WRITE_WAIT_SECONDS
    ) -> dict[str, Any]:
        """Wait for the given job's ending event (`done` or `error`), or raise TimeoutError."""
        async with asyncio.timeout(wait_seconds):
            async for event in self.events(job_id, block_ms=500):
                if event["kind"] in ENDING_EVENTS:
                    return event
        raise TimeoutError(f"Job {job_id} did not finish.")

    async def seen(self, item: Keyed) -> bool:
        return bool(await self.redis.exists(seen_key(item)))

    async def mark_seen(self, item: Keyed) -> bool:
        """Record an item; False if it was already recorded."""
        return bool(await self.redis.set(seen_key(item), "1", nx=True, ex=SEEN_TTL_SECONDS))

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(JOBS, GROUP, id="0", mkstream=True)
        except ResponseError as ex:
            if "BUSYGROUP" not in str(ex):
                raise

    async def claim(self, consumer: str, block_ms: int = 5000) -> Job | None:
        """Next job for this consumer: first any abandoned one, then a new one."""
        claimed: list[Any] = await self.redis.xautoclaim(
            JOBS, GROUP, consumer, CLAIM_IDLE_MS, "0-0", count=1
        )
        entries = cast("list[tuple[str, dict[str, str]]]", claimed[1])
        if not entries:
            read = cast(
                "list[tuple[str, list[tuple[str, dict[str, str]]]]] | None",
                await self.redis.xreadgroup(GROUP, consumer, {JOBS: ">"}, count=1, block=block_ms),
            )
            entries = read[0][1] if read else []
        if not entries:
            return None
        entry_id, fields = entries[0]
        return Job(
            entry_id,
            fields["job_id"],
            fields.get("conversation_id", ""),
            fields.get("kind", CHAT),
            json.loads(fields.get("data", "{}")),
            fields.get(telemetry.TRACEPARENT, ""),
        )

    async def ack(self, job: Job) -> None:
        await self.redis.xack(JOBS, GROUP, job.entry_id)
        await self.redis.xdel(JOBS, job.entry_id)

    async def renew(self, consumer: str, job: Job) -> None:
        """Reset the idle time of a job this consumer is running."""
        await self.redis.xclaim(JOBS, GROUP, consumer, 0, [job.entry_id], justid=True)

    async def request_stop(self, job_id: str) -> None:
        """Ask the worker running the given job to stop it."""
        await self.redis.set(stop_key(job_id), "1", ex=EVENTS_TTL_SECONDS)

    async def stop_requested(self, job_id: str) -> bool:
        """Return True if someone asked to stop the given job."""
        return bool(await self.redis.exists(stop_key(job_id)))

    async def emit(self, job_id: str, kind: str, **data: object) -> None:
        key = events_key(job_id)
        await self.redis.xadd(key, {"kind": kind, "data": json.dumps(data)})
        await self.redis.expire(key, EVENTS_TTL_SECONDS)

    async def has_ended(self, job_id: str) -> bool:
        """Return True if the job's event stream already holds its `done` or `error`."""
        last = cast(
            "list[tuple[str, dict[str, str]]]",
            await self.redis.xrevrange(events_key(job_id), count=1),
        )
        return bool(last) and last[0][1]["kind"] in ENDING_EVENTS

    async def events(self, job_id: str, block_ms: int = 15000) -> AsyncIterator[dict[str, Any]]:
        """Replay then follow a job's events until `done` or `error`."""
        key = events_key(job_id)
        last = "0"
        while True:
            read = cast(
                "list[tuple[str, list[tuple[str, dict[str, str]]]]] | None",
                await self.redis.xread({key: last}, block=block_ms),
            )
            if not read:
                yield {"kind": "ping"}
                continue
            for entry_id, fields in read[0][1]:
                last = entry_id
                event = {"kind": fields["kind"], **json.loads(fields["data"])}
                yield event
                if event["kind"] in ENDING_EVENTS:
                    return

    async def unfinished(self) -> dict[str, str]:
        """Return the job each conversation has queued or running, by conversation id."""
        entries = cast(
            "list[tuple[str, dict[str, str]]]",
            await self.redis.xrange(JOBS, count=UNFINISHED_SCAN),
        )
        return {
            fields["conversation_id"]: fields["job_id"]
            for _, fields in entries
            if fields.get("conversation_id")
        }

    async def consumers(self) -> list[dict[str, Any]]:
        """Return the group's consumers, or none if the group does not exist yet."""
        with contextlib.suppress(ResponseError):
            return await self.redis.xinfo_consumers(JOBS, GROUP)
        return []

    async def prune_consumers(self) -> int:
        """Delete idle consumers with no pending entries and return how many."""
        stale = [
            str(c["name"])
            for c in await self.consumers()
            if int(c["idle"]) > STALE_CONSUMER_IDLE_MS and int(c["pending"]) == 0
        ]
        for name in stale:
            await self.redis.xgroup_delconsumer(JOBS, GROUP, name)
        return len(stale)

    async def status(self) -> dict[str, int]:
        waiting = int(await self.redis.xlen(JOBS))
        try:
            pending: dict[str, Any] = await self.redis.xpending(JOBS, GROUP)
            in_flight = int(pending["pending"])
        except ResponseError:
            in_flight = 0
        live = [c for c in await self.consumers() if int(c["idle"]) < LIVE_WORKER_IDLE_MS]
        return {"waiting": waiting - in_flight, "in_flight": in_flight, "workers": len(live)}

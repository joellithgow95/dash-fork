## Context

A conversation is a row with a title, a mode, a model, an origin and an `updated_at`. The worker runs a turn for it when a job arrives: `chat` from the web UI, `routine` from the sweep, `review` from the GitHub webhook, `dream` from the nightly job, and `resume` once a person has answered a turn's approvals. The inbox holds approvals and messages, each linked to the conversation it came from.

The web app builds its inbox from two things: open inbox items, and conversations whose job the same browser tab is following. A routine run the sweep started is invisible while it works, and any thread is invisible once it is idle.

Claude Code's Projects give the reference shape: threads move through Working, Waiting on you, Ready for review, Idle and Resolved, and resolve after a week with no activity. Its weak spot, seen in use, is that the coordinator works from summaries of what threads reported, so its picture drifts. This design keeps one record and derives every view from it.

## The parts

| Part | What it holds or does |
|---|---|
| `conversations` | `status`, `resolved_at`, `resolved_by`, `resolved_note`, `read_at`, `replied_at` |
| `thread_tasks` | One row per task: title, status, position, `fixed` |
| Worker, end of a turn | Decides whether the thread resolves |
| Worker, sweep | Resolves threads idle past the backstop |
| Queue | Answers "which conversations have an unfinished job" from `dash:jobs` |
| Agent tools | `add_tasks`, `update_task`, `resolve_thread` |
| API | Returns each conversation with its state, progress and running job; resolve, reopen, read, tasks |
| Web app | Inbox sections, thread header and task list, thread list labels |

## Decisions

**Status is stored, state is derived.** Only `open` or `resolved` is written. The state a person sees is computed on every read, in this order:

```mermaid
flowchart TD
    row["Conversation"] --> resolved{"status is resolved?"}
    resolved -- yes --> r["resolved"]
    resolved -- no --> approval{"open approval?"}
    approval -- yes --> n["needs_you"]
    approval -- no --> job{"unfinished job?"}
    job -- yes --> w["working"]
    job -- no --> reply{"reply newer than last read?"}
    reply -- yes --> u["unread"]
    reply -- no --> i["idle"]
```

- Alternative: store the state and update it on each event. That is a second copy of facts the inbox, the queue and the messages already hold, and it is the drift this change exists to avoid.

**"Working" comes from the queue.** A job's entry stays on `dash:jobs` from the moment it is queued until the worker acks it, so the entries on the stream are exactly the unfinished jobs. The API reads them (at most 200) and maps conversation to job. A routine run nobody is watching now shows as working, and the web app can follow its events.
- Alternative: a `running_job` column the worker sets and clears. A worker that dies leaves it set, and the queue already knows.

**"Unread" needs two timestamps.** `replied_at` is set when an assistant message is stored. `read_at` is set when a person opens the thread or writes to it. Unread is `replied_at > read_at`. `updated_at` can't serve, because the person's own message moves it too.

**Tasks are rows, not prose.** A list in the reply text can't be counted, can't be shown as progress and can't decide anything. Each task has a status of `pending`, `in_progress`, `done` or `dropped`; the last two are closed.
- The agent adds tasks and changes their status. It can't delete one, so the list is also a record of what was planned.
- A `fixed` task can't be dropped. Nothing creates one yet. Workflows will, for steps the person wrote.
- At most 50 tasks per thread.
- The current list is put in the turn's instructions, so the agent sees it after a reload or a resume without spending a tool call.

**Task tools never ask.** They change only the thread's own bookkeeping. In `manual` mode every tool asks, and in `auto` mode every tool that isn't read-only costs a classifier call; neither makes sense for ticking a box. The three tools are marked internal: offered in every mode, including plan mode, and never held for approval.

**Who resolves.** The rule is the same everywhere: the work is done and nothing waits on the person.

| Thread | Resolves when | `resolved_by` |
|---|---|---|
| Has tasks | A turn ends cleanly with every task closed | `tasks` |
| No tasks, chat | The agent calls `resolve_thread` | `agent` |
| Started by dash (routine, review, dream) | Its run ends cleanly with no task open | `run` |
| Any | A person resolves it | `user` |
| Any | Idle past the backstop, no open approval | `idle` |

"Ends cleanly" means the turn was not stopped and waits on no approval. A run that fails leaves its thread open, next to the failure message it already leaves in the inbox.

- `resolve_thread` is refused while a task is open, so the agent can't close over unfinished work. It takes a one-line note that the thread card shows.
- An open inbox *message* does not hold a thread open. A routine that leaves a note and finishes is done; the note stays in the inbox until it is read. An open *approval* does hold it open.

**Resolving is cheap to undo.** A new message from the person reopens the thread in the same write that stores the message, so the agent is told not to ask before resolving. A wrong resolve costs one click or one message.

**The backstop is a sweep step.** Each sweep resolves open threads whose `updated_at` is older than `THREAD_IDLE_DAYS` and that have no open approval. With self-resolve it rarely fires; it is there for abandoned chats.

**The inbox is still one list.** Sections, in order: Needs you, Working, New replies, Recent. Recent is capped at five idle threads so it can't fill the screen. A thread with tasks shows "3 of 5" and a bar. Resolved threads are only in the Threads index.

**What resolving does not do yet.** It does not extract memories for the whole thread or delete the sandbox workspace. Both are natural next steps, and both need a decision about reopening first: a reopened thread expects its files.

## Lifecycle of one thread

```mermaid
sequenceDiagram
    participant P as Person
    participant A as API
    participant Q as Queue
    participant W as Worker
    participant D as Postgres
    P->>A: message
    A->>D: store message, status open, read_at now
    A->>Q: chat job
    Note over A,Q: state is working
    W->>Q: claim job
    W->>D: add_tasks, update_task
    W->>D: store reply, replied_at now
    W->>D: every task closed, so status resolved
    W->>Q: ack
    Note over A,D: state is resolved
    P->>A: another message
    A->>D: status open again
```

## Risks / Trade-offs

- **The agent resolves too eagerly.** A resolved thread only leaves the inbox; it stays in Threads and reopens on a message. The instructions limit `resolve_thread` to finished requests.
- **The agent never resolves.** The thread sits in Recent until the backstop. That is today's behaviour with a bound on it.
- **Reading the queue on every conversation list.** One `XRANGE` capped at 200 entries. The stream only holds unfinished jobs, so it is short.
- **A task list the model forgets to update.** The list is in its instructions each turn, and an unticked list only delays the resolve.

## Migration Plan

Migration 0015 adds the columns and the table. Existing conversations become `open` with `read_at` set to now, so nothing shows as unread on the day of the upgrade. The first sweep then resolves those idle for more than `THREAD_IDLE_DAYS` as `idle`. Downgrade drops the table and the columns.

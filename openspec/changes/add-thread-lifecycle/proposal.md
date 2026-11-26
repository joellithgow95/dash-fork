## Why

A conversation in dash has no end. It is created, written to and, at most, deleted. Three things follow from that:

- **The inbox goes quiet.** It lists a thread only while it has an open inbox item or a job the same browser started. A thread dash answered an hour ago is gone from it, so an idle dash shows nothing to pick back up.
- **Nothing says "dash finished and you haven't looked".** Whether a reply was read is not recorded, so the agent would have to remember to call `leave_message` to say it is done.
- **The agent has no list of what it is doing.** A person can't see how far a long piece of work has got, and nothing but the model's own judgement says when the work is over.

Short threads that end are also the shape the router and workflows need: a workflow's run is a thread that starts, does its steps and resolves.

## What Changes

- **A thread has a status.** A conversation is `open` or `resolved`, and records when it was resolved, by what (`agent`, `tasks`, `run`, `idle` or `user`) and a one-line note.
- **A thread has a state, derived from the record.** `needs_you` (an open approval), `working` (a job queued or running), `unread` (a reply newer than the person's last read), `idle` or `resolved`. No client or model has to keep it.
- **A read marker.** Opening a thread marks it read, and so does writing to it.
- **A task list per thread.** The agent gets `add_tasks`, `update_task` and `resolve_thread`. Tasks are rows a person can read as progress. A task can be `fixed`, which the agent can finish but not drop. A later change uses that for a workflow's steps.
- **Threads resolve themselves.**
  - A thread with a task list resolves when a turn ends with every task closed.
  - A thread without one resolves when the agent calls `resolve_thread`.
  - A thread dash started (a routine run, a review, a dream) resolves when its run ends with nothing left open.
  - A turn that was stopped, or that waits on an approval, never resolves the thread.
- **A new message reopens a resolved thread.** A person can also resolve and reopen by hand.
- **An idle backstop.** The worker's sweep resolves an open thread with no activity for `THREAD_IDLE_DAYS` (default 7) and no open approval.
- **The inbox shows threads, not only items.** Below "Needs you" and "Working" it lists threads with unread replies, then the five most recent idle threads. Resolved threads leave it. A thread with tasks shows its progress.
- **The thread view** shows the state, the task list, and Resolve or Reopen.
- **The agent is told about threads.** Its instructions say what tasks and resolving are for, and that `leave_message` is for a finding worth keeping and not for saying it is done.
- Nothing is **BREAKING**. Existing conversations become open threads, marked read. The first sweep resolves the ones idle for more than a week.

Out of scope:
- A memory pass or freeing the sandbox workspace when a thread resolves.
- A person adding or editing tasks.
- Linking a thread to the pull requests it opens.
- Workflows and their fixed steps, which the next change adds on top of this one.

## Capabilities

### New Capabilities

- `threads`: a conversation's status and derived state, the read marker, tasks, resolving, reopening and the idle backstop.

### Modified Capabilities

- `chat`: a conversation is returned with its thread fields, and the list can be narrowed by status.
- `agent-tools`: the agent gets the task and resolve tools, which never wait for approval.

## Impact

- Code: migration 0015 (five conversation columns and a `thread_tasks` table), a `threads` module, three agent tools, the worker's turn ending and sweep, a queue read of unfinished jobs, API routes, and the inbox, thread and thread-list views in the web app.
- Operators: `THREAD_IDLE_DAYS` (default 7, `0` turns the backstop off). No new pod or job.
- Cost: no extra model calls. The task tools add three tool definitions and a short paragraph of instructions to each turn.

## ADDED Requirements

### Requirement: A thread is open or resolved

The system SHALL store on every conversation a `status` of `open` or `resolved`. A resolved conversation SHALL also carry `resolved_at`, `resolved_by` (one of `agent`, `tasks`, `run`, `idle` or `user`) and a `resolved_note` of at most 500 characters. A new conversation SHALL be `open`.

#### Scenario: A new conversation

- **WHEN** a client creates a conversation
- **THEN** its `status` is `open` and its `resolved_at` is null

#### Scenario: Existing conversations

- **WHEN** the migration runs on existing conversations
- **THEN** each is `open` and counts as read

### Requirement: A thread's state is derived from the record

The system SHALL return a `state` with every conversation, computed when it is read as the first that applies:
- `resolved` when its status is `resolved`
- `needs_you` when it has an open approval
- `working` when a job for it is queued or running
- `unread` when it has an assistant reply newer than the person's last read
- `idle` otherwise

A `working` conversation SHALL also carry the `job_id` of that job.

#### Scenario: A reply nobody has read

- **WHEN** the worker stores a reply and the person has not opened the thread since
- **THEN** its state is `unread`

#### Scenario: A routine run in progress

- **WHEN** the sweep has queued a routine's run and the worker has not finished it
- **THEN** the run's conversation has state `working` and the run's `job_id`

#### Scenario: An approval outranks a running job

- **WHEN** a conversation has an open approval
- **THEN** its state is `needs_you`

### Requirement: Reading a thread is recorded

The system SHALL accept `POST /api/conversations/{id}/read`, record the time as the person's last read and return 204, or 404 for an unknown conversation. A user message SHALL also count as a read.

#### Scenario: Opening a thread

- **WHEN** a client marks an `unread` conversation read
- **THEN** its state is `idle`

### Requirement: A thread has a task list

The system SHALL keep tasks per conversation, each with an `id`, a `title` of at most 200 characters, a `status` (`pending`, `in_progress`, `done` or `dropped`), a `position` and a `fixed` flag. `done` and `dropped` are closed. A conversation SHALL hold at most 50 tasks. `GET /api/conversations/{id}/tasks` SHALL list them in order, and every conversation SHALL be returned with `tasks` as `{"done": <closed>, "total": <all>}`.

#### Scenario: Progress on the list

- **WHEN** a conversation has three tasks and one is done
- **THEN** it is returned with `tasks` equal to `{"done": 1, "total": 3}`

#### Scenario: A dropped task counts as closed

- **WHEN** a conversation's two tasks are `done` and `dropped`
- **THEN** it is returned with `tasks` equal to `{"done": 2, "total": 2}`

### Requirement: The agent keeps the task list

The agent SHALL have `add_tasks`, which appends up to 20 tasks to its conversation's list and returns them, and `update_task`, which sets one task's status. `update_task` SHALL refuse a task of another conversation and SHALL refuse to drop a `fixed` task. The system SHALL give the agent the current list in each turn's instructions.

#### Scenario: Planning the work

- **WHEN** the agent calls `add_tasks` with two titles
- **THEN** the conversation has two `pending` tasks in that order

#### Scenario: A fixed task can't be dropped

- **WHEN** the agent calls `update_task` to set a `fixed` task to `dropped`
- **THEN** the call is refused and the task keeps its status

#### Scenario: Too many tasks

- **WHEN** adding the given tasks would take the conversation past 50
- **THEN** the call is refused and no task is added

### Requirement: A thread resolves when its work is done

At the end of a turn that was not stopped and waits on no approval, the system SHALL resolve the conversation:
- with `resolved_by` `tasks`, when it has tasks and every one is closed
- with `resolved_by` `run`, when dash started it (its origin is not `chat`) and no task is open

A conversation that ends a turn waiting on an approval SHALL be `open`.

#### Scenario: The last task is done

- **WHEN** a chat turn ends and every task of the conversation is closed
- **THEN** the conversation is `resolved` by `tasks`

#### Scenario: A chat with no task list

- **WHEN** a chat turn ends, the conversation has no tasks and the agent did not call `resolve_thread`
- **THEN** the conversation stays `open`

#### Scenario: A routine run finishes

- **WHEN** a routine's run ends without stopping or waiting
- **THEN** its conversation is `resolved` by `run`

#### Scenario: A turn that waits

- **WHEN** a turn ends waiting on an approval
- **THEN** the conversation is `open`, whatever its tasks say

### Requirement: The agent can resolve its thread

The agent SHALL have `resolve_thread`, which resolves its conversation with `resolved_by` `agent` and the note it gives. The call SHALL be refused while a task of the conversation is open.

#### Scenario: A finished request

- **WHEN** the agent calls `resolve_thread` with a note and the conversation has no open task
- **THEN** the conversation is `resolved` by `agent` and carries the note

#### Scenario: Resolving over open work

- **WHEN** the agent calls `resolve_thread` while a task is `pending`
- **THEN** the call is refused, names the open task and the conversation stays `open`

### Requirement: A person can resolve and reopen a thread

The system SHALL accept `POST /api/conversations/{id}/resolve`, which resolves an open conversation with `resolved_by` `user`, and `POST /api/conversations/{id}/reopen`, which opens a resolved one. Both SHALL return the conversation, and 404 for an unknown one. Resolving SHALL return 409 while the conversation has an open approval. A user message sent to a resolved conversation SHALL reopen it.

#### Scenario: Writing to a resolved thread

- **WHEN** a client sends a message to a resolved conversation
- **THEN** the conversation is `open` and a reply job is queued

#### Scenario: Resolving with an approval open

- **WHEN** a client resolves a conversation that has an open approval
- **THEN** the response is 409 and the conversation stays `open`

### Requirement: Idle threads resolve by themselves

The worker's sweep SHALL resolve, with `resolved_by` `idle`, every open conversation with no activity for `THREAD_IDLE_DAYS` (default 7) and no open approval. A value of `0` SHALL turn this off.

#### Scenario: An abandoned chat

- **WHEN** an open conversation was last active eight days ago and has no open approval
- **THEN** the next sweep resolves it by `idle`

#### Scenario: Waiting on the person

- **WHEN** an open conversation was last active eight days ago and has an open approval
- **THEN** the sweep leaves it open

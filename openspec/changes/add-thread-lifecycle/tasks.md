## 1. Storage

- [x] 1.1 Add the thread columns to `conversations` and the `thread_tasks` table with migration 0015. Verify: one migration head, and on Postgres existing rows come back `open` and read.
- [x] 1.2 Store status changes, the read marker and `replied_at` with the message writes. Verify: a user message reopens and marks read, and an assistant message sets `replied_at`.

## 2. State

- [x] 2.1 Read unfinished jobs from `dash:jobs` by conversation. Verify: a queued and a claimed job both appear, and an acked one does not.
- [x] 2.2 Derive the state and return the thread fields on every conversation response. Verify: a test per state and its precedence.

## 3. Tasks and resolving

- [x] 3.1 Add the task store and the `add_tasks`, `update_task` and `resolve_thread` tools. Verify: refusals for a foreign task, a dropped fixed task, the cap and an early resolve.
- [x] 3.2 Mark the thread tools internal in the policy. Verify: no approval in `manual` mode, and they are offered in `plan` mode.
- [x] 3.3 Resolve at the end of a turn and tell the agent about threads. Verify: tests for tasks, a run, a stopped turn and a waiting turn.
- [x] 3.4 Resolve idle threads in the sweep. Verify: on Postgres, an old thread resolves and one with an open approval does not.

## 4. API

- [x] 4.1 Add resolve, reopen, read and the task list, and the `status` filter. Verify: 404, 409 and 422 cases.

## 5. Web app

- [x] 5.1 Show unread and recent threads and task progress in the inbox. Verify: unit tests for the grouping, and by eye.
- [ ] 5.2 Show the state, the task list and Resolve or Reopen in the thread. Verify: by eye on a running stack.

## 6. Checks

- [ ] 6.1 Ruff, pyright and the tests pass, the web app builds, and `openspec validate --all --strict` passes.

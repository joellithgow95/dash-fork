## Why

Deleting a conversation removes its rows but never its directory in the sandbox: workspace files, repository clones and hub clones stay, and the 10Gi sandbox volume fills up. Mounts are frozen read-only, so nothing can remove them with a plain `rm`, and the API process cannot reach the sandbox.

## What Changes

- The worker's periodic sweep, at most once an hour, lists the session directories in the sandbox, asks the database which of them are still conversations, and deletes the orphans.
- A directory is deleted only when it has not changed for 24 hours, and at most 20 are deleted per run.
- Deletion makes directories writable, removes the tree, and never follows or changes anything a link points to, so hubs, mirrors and shared directories are untouched.
- A failure is logged and never fails the sweep.

## Capabilities

### New Capabilities

- `workspace-sessions`: removing the sandbox directories of deleted conversations.

### Modified Capabilities

None.

## Impact

- Code: shell builders in the workspace module, `Store.existing_conversations`, a reconcile step in the worker sweep, the worker's sandbox wiring, tests.
- Operators: nothing to configure. Only workers with a sandbox (`SANDBOX_HOST`) do it.
- Out of scope: removing a directory the moment its conversation is deleted, a new job kind, and a size quota per session.

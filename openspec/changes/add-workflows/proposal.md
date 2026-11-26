## Why

Dash has three ways to start work without a person typing, and each one fuses *what to do* with *when to do it*:

- A **routine** is one row holding a prompt, a mode and a schedule. The same prompt can't run on two schedules, by hand, or on an event.
- A **PR review** is a prompt written into the webhook's code. Changing how dash reviews means a deploy.
- A **source update** has no prompt at all, only a fixed route.

A run also can't say which model it wants, which hubs and repositories it needs, or what "done" means, although a conversation can now hold all of those. And nothing lets a person write down the steps a run must go through.

Tag managers solved the same shape by separating the thing that runs from the thing that fires it. This change does that for dash.

## What Changes

- **A workflow says what to do.** A name, instructions, optional steps, a mode, an optional model, the hubs and repositories to load, and labels.
- **A trigger says when.** A row that points at a workflow. This change has two kinds: `schedule` (a cron expression or one time) and `github` (a pull request event). A workflow can have several triggers, or none.
- **A run is a thread.** Starting a workflow creates a conversation with the workflow's mode, model and mounts, and runs it. It resolves like any thread dash starts.
- **A workflow can be run by hand**, with no trigger, from the API and the web app.
- **Steps are optional.** Without steps a run is one turn guided by the instructions, and the agent may keep its own task list. With steps, each becomes a fixed task and the worker walks them in order, one turn per step, so a step can't be skipped or dropped.
- **Routines fold in.** A routine is a schedule trigger and its workflow. The `routines` table becomes `triggers`, and each existing routine's prompt, mode and labels move to a workflow of its own. The notify flag is dropped: a routine that had it on gets a line in its instructions asking for its final reply instead. The routines API and the agent's routine tools keep working and now read through to the workflow.
- **PR review folds in.** The review prompt becomes the built-in workflow `pr-review`, with a `github` trigger. Its instructions can be edited and its trigger turned off without a deploy.
- **The agent can read and write workflows.** `list_workflows` is free. `save_workflow` asks a person every time, and a run a workflow started can't call it.
- **One Workflows view replaces Routines.** It lists workflows with their triggers. A workflow's page edits it, adds, changes, pauses and removes its schedules, switches its event triggers, and runs it now. Old `/routines` links open the workflow.
- **BREAKING** for the database only: `routines` is renamed. Migration 0016 moves the data, and the API responses keep their shape.

Out of scope:
- Triggers on source updates and other queue events. The router's rules stage will match those against triggers in a later change.
- Script steps, which the next change adds.
- Per-workflow budgets and tool limits. `labels` is where budgets will attach.
- Workflows as files in a hub. They are rows, so the worker's sweep and the API can query them.

## Capabilities

### New Capabilities

- `workflows`: what a workflow and a trigger are, how a run starts and walks its steps, how routines and PR review map onto them, and the agent's workflow tools.

### Modified Capabilities

- `chat`: a conversation records the workflow that started it and may have the origin `workflow`.

## Impact

- Code: migration 0016 (`workflows`, `routines` renamed to `triggers`, `conversations.workflow_id`), a `workflows` module (models, store, API), the routines store rewritten over the two tables, the worker's run handler, the review webhook, two agent tools, and a Workflows view.
- API: new `/api/workflows` routes. `/api/routines` responses gain `workflow_id`, and `POST /api/routines` accepts a `workflow_id` in place of a name and prompt.
- Data: every routine becomes one workflow and one trigger. Conversations keep their `routine_id`, which now names the trigger.
- Security: a workflow is stored text the agent will act on later, unattended. `save_workflow` always asks, shows the whole workflow, can't be covered by an "allow always" rule, and is withheld from runs.

## Context

After `add-thread-lifecycle`, a conversation is a thread with a status, a task list and an end, and it already carries a mode, a model and workspace mounts. What starts a thread is still scattered:

| Starter | Where its prompt lives | Where its timing lives |
|---|---|---|
| Chat | The person's message | Now |
| Routine | `routines.prompt` | `routines.cron` or `run_at`, same row |
| PR review | `PROMPT` in `webhook.py` | The GitHub webhook |
| Dream | `DREAM_TASK` in `wiki.py` | A Kubernetes CronJob |

The model this change borrows is a tag manager's: tags (what runs) and triggers (what fires them) are separate objects, and one tag can have many triggers.

## The parts

```mermaid
flowchart LR
    subgraph when["Triggers"]
        cron["schedule: cron or one time"]
        gh["github: pull request event"]
        hand["by hand: Run now"]
    end
    workflow["Workflow: instructions, steps, mode, model, mounts"]
    run["Run: a thread"]
    cron --> workflow
    gh --> workflow
    hand --> workflow
    workflow --> run
    run --> inbox["Inbox: approvals, messages, progress"]
```

| Part | Table | What it holds |
|---|---|---|
| Workflow | `workflows` | `name`, `instructions`, `steps`, `mode`, `model`, `mounts`, `labels`, `owner`, `builtin` |
| Trigger | `triggers` | `workflow_id`, `kind`, the schedule and its run marker, `enabled`, `owner`, `expires_at` |
| Run | `conversations` | `workflow_id`, `routine_id` (the trigger), plus everything a thread has |
| Step progress | `thread_tasks` | One `fixed` task per step |

## Decisions

**Workflows are rows.** A workflow as a folder in a hub would give git history and let the agent edit it with the tools it has. But the sweep must find due triggers and join them to their workflow in one query, the API must list and validate them, and the upstream maintainer keeps configuration in Postgres. Rows it is. Scripts, when they arrive, still live in a hub, and a step points at one.

**`routines` becomes `triggers`; "routine" stays as a view.** A routine is what a person calls a workflow on a schedule, and the agent has tools named for it. So the word stays in the API and the tools, and means "a schedule trigger and its workflow":
- `GET /api/routines` lists schedule triggers, each with its workflow's name, prompt (the instructions), mode and labels. The notify flag is gone: see below.
- Changing a routine's schedule changes the trigger. Changing its name, prompt, mode or labels changes the workflow, and so every other trigger of that workflow.
- Deleting a routine deletes the trigger. It also deletes the workflow when that was its last trigger and the routine created it, so `schedule_routine` followed by a delete leaves nothing behind.
- Alternative: drop the routines API and tools for trigger ones. That breaks the agent's vocabulary and the web app for no gain.

**No "done when" field.** What a run is for and when it is finished both go in the instructions. A separate field read as if something checked it, and nothing does.

**No "send every reply" switch.** A routine had `notify_always`, which put every run's final reply in the inbox. A workflow doesn't: a run reaches the person when its instructions tell it to, with `leave_message`, and a failed run always does. Migration 0016 keeps what an existing routine did by adding "When you finish, send me your final reply with leave_message." to its instructions when the flag was on, and the downgrade turns that sentence back into the flag.

**One workflow per migrated routine.** Migration 0016 creates a workflow for each routine row and points the trigger at it. No attempt is made to merge routines with equal prompts.

**A run is started by a job, as before.** A schedule fire keeps the job kind `routine` and its deterministic id. A run by hand uses a new kind, `workflow`. Both reach the same handler.

| Start | Job kind | Conversation origin | `routine_id` | `workflow_id` |
|---|---|---|---|---|
| Schedule fires | `routine` | `routine` | the trigger | the workflow |
| Run now | `workflow` | `workflow` | none | the workflow |
| GitHub pull request | `review` | `review` | the trigger | `pr-review` |

**What a run is given.** The worker creates the conversation with the workflow's mode and model, loads its mounts (those the catalog still holds), and stores the instructions as the first message. The turn's instructions add the unattended-run hint. A model the catalog no longer holds falls back to the default, the same as for a chat.

**Steps make the worker the driver.** This is the difference between a loose workflow and a fixed one, and there is no flag for it: a workflow either has steps or it doesn't.

```mermaid
flowchart TD
    start["Run starts"] --> has{"Workflow has steps?"}
    has -- no --> one["One turn on the instructions"]
    one --> settle
    has -- yes --> seed["One fixed task per step"]
    seed --> next{"Next open step?"}
    next -- none --> settle["Thread settles: resolved if nothing is open"]
    next -- yes --> turn["Mark it in progress, run one turn on the step"]
    turn --> how{"How did the turn end?"}
    how -- "cleanly" --> done["Mark the step done"] --> next
    how -- "waits on an approval" --> park["Job ends. The resume job continues the walk"]
    how -- "failed or stopped" --> stop["Step stays in progress, thread stays open"]
```

- The worker, not the model, marks a step done, so a step can't be skipped. The agent can still add tasks of its own inside a step.
- Each step is a new turn in the same conversation, so later steps see earlier ones.
- A walk can outlast one job timeout, so each step gets the full `JOB_TIMEOUT_SECONDS`: the worker moves the job's deadline on as each step starts.
- Every step runs in the same job, so the browser follows one stream. Only the last step's turn, or the one that stops or waits, ends the job.
- A run that ends with a step open leaves the thread open, and the existing failure message says why.
- Alternative: give the agent the list and trust it to tick every box. Cheaper, but then "fixed" is only a suggestion, and a script step (next change) could not sit between two agent steps.

**PR review is a built-in workflow.** Migration 0016 inserts a workflow with `builtin` set to `pr-review` and the review guidance as its instructions, plus an enabled `github` trigger. The webhook looks the workflow up, appends the event (the PR, the round note and the fenced payload) and queues the review as it does today. Posting the reply to the PR stays in the review handler.
- A built-in workflow can be edited but not deleted, given steps or run by hand. Turning its trigger off makes the webhook answer 204.
- The review's thread opens like any run, so it takes the workflow's mode, model and mounts. It keeps its `review <pr> @ <sha>` title.
- The webhook still names the PR and the exact `gh pr diff` command after the instructions, so edited instructions don't have to.
- The size and round caps stay in the webhook. They are about the event, not the workflow.

**Dream and scrape stay built-in jobs.** They are Kubernetes CronJobs with their own handlers, and they keep their read-only rows in the routines list. Moving them is a later choice.

**The agent proposes, a person approves.** `save_workflow` creates or replaces a workflow and is `ask` in every mode, like `schedule_routine`, for the same reason: it is the agent writing instructions it will follow later with nobody watching. The approval card shows the full workflow. An "allow always" rule can't cover it, and a run started by a workflow or an event is not offered it or `schedule_routine`. Reviews count: a pull request's text is untrusted, so a review must not be able to write future work. The agent can't replace a built-in workflow.
- `schedule_routine` takes a `workflow_id` in place of a name and prompt, so the agent can put an existing workflow on a schedule.
- `list_workflows` is read-only.

**Limits carry over.** The agent-created caps (floor, count, 7-day expiry) are about schedules, so they stay on triggers. A workflow has no limit of its own in this change.

## The web app

A person sees one thing, a workflow, with its schedules and runs inside it. "Routine" is no longer a word in the web app.

- **Workflows** replaces the Routines view in the rail and the side panel. Lists are split into "My workflows" and "Built in" (PR review, and the scrape and dream jobs). Where a built-in job is scheduled is its own page's business, not the list's.
- **The side panel** runs a workflow (**Run →**, which opens the run's thread), pauses or resumes it (every trigger off, or back on), and links each row to its last run. Clicking the name opens the workflow's page.
- **The Workflows page** lists each workflow with its triggers as chips ("Weekdays at 07:00", "On pull requests", or "By hand"), its step count and its last run.
- **A workflow's page** shows its instructions, steps, settings and runs, with **Run now**, **Pause** or **Resume**, **Edit** and **Delete**. Under "When it runs" each trigger has its next run and time zone, **Turn off** or **on**, and for a schedule **Edit**, **Remove**, and **Renew** when the agent's 7-day expiry applies. **Add schedule** opens the schedule picker in place.
- **The form** edits the name, instructions, steps (agent or script), mode, model and hubs. Creating a workflow can also give it its first schedule, under "When it runs".
- **Old links** to `/routines` and `/routines/<id>` open Workflows and the workflow that schedule belongs to.
- **Threads** has one "Workflow runs" filter for runs started by a schedule or by hand.
- A run's thread shows its steps as the task list from `add-thread-lifecycle`, and the inbox shows "2 of 4" on it while it works.

## Risks / Trade-offs

- **The routines API stays.** The agent's tools and old clients still speak it, and it reads through to workflows, so nothing is lost by the view going away.
- **A long walk holds a worker.** One worker runs one job at a time. Steps that wait on approvals release it, and the per-step timeout bounds the rest.
- **Step turns cost a model call each.** That is the price of the worker being the driver. Workflows without steps cost what a routine costs today.
- **The migration renames a table under a running worker.** Deploys already run migrations at start, and the old worker's claim query fails closed (it logs and retries) until it is replaced.

## Migration Plan

Migration 0016, in one transaction:
1. Create `workflows`.
2. Insert one workflow per routine and remember the pairing.
3. Rename `routines` to `triggers`, add `workflow_id` and `kind`, fill them, drop the moved columns.
4. Add `conversations.workflow_id` and fill it from each conversation's trigger.
5. Insert the `pr-review` workflow and its `github` trigger.

Downgrade puts the columns back on `routines` from each trigger's workflow, drops triggers that are not schedules, and drops `workflows`.

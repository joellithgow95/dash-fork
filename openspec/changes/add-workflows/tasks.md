## 1. Storage

- [x] 1.1 Add `workflows`, rename `routines` to `triggers` and move the definition fields with migration 0016. Verify: on Postgres, a routine inserted at 0015 reads back unchanged through the routines API, and the migration goes down and up again.
- [x] 1.2 Seed the `pr-review` workflow and its `github` trigger. Verify: both exist after the migration, once.

## 2. Workflows

- [x] 2.1 Add the workflow models, store and API. Verify: tests for create, change, delete, the 404, 409 and 422 cases, and triggers listed with each workflow.
- [x] 2.2 Rewrite the routines store over triggers and workflows. Verify: the existing routine tests pass, plus scheduling by `workflow_id` and the two delete cases.

## 3. Runs

- [x] 3.1 Start a run from a workflow: mode, model, mounts, instructions, done-when and the hint. Verify: a test per field, and a mount or model the catalog dropped.
- [x] 3.2 Run by hand with the `workflow` job kind and origin. Verify: the API queues the job and the worker runs it.
- [x] 3.3 Walk steps in order, through an approval and a failure. Verify: tests for the four step scenarios, and that each step extends the deadline.

## 4. Review

- [x] 4.1 Read the review instructions from the `pr-review` workflow and honour its trigger. Verify: edited instructions reach the first message, and a disabled trigger answers 204.

## 5. Agent tools

- [x] 5.1 Add `list_workflows` and `save_workflow`, and `workflow_id` on `schedule_routine`. Verify: `save_workflow` asks in auto mode, is not saveable and is withheld in a run.

## 6. Web app

- [x] 6.1 Add the Workflows view: list, form, triggers and Run now. Verify: unit tests for the trigger labels, and by eye (pending: on the deployed build).
- [x] 6.2 Link a routine to its workflow. Verify: by eye (pending: on the deployed build).

## 7. Checks

- [x] 7.1 Ruff, pyright and the tests pass, the web app builds, and `openspec validate --all --strict` passes.

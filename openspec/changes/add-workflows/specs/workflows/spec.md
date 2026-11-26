## ADDED Requirements

### Requirement: A workflow says what a run does

The system SHALL store workflows, each with an `id`, a `name`, `instructions`, `steps`, a `mode` (`manual`, `fast_forward` or `auto`), an optional `model`, `mounts`, `labels` and an `owner` (`user` or `agent`). A new workflow SHALL default to no steps, mode `fast_forward`, the default model, no mounts and owner `user`.

#### Scenario: A workflow with no steps

- **WHEN** a client creates a workflow with a name and instructions only
- **THEN** it is stored with no steps, mode `fast_forward`, no model, no mounts and owner `user`

### Requirement: A workflow's fields are checked

The system SHALL accept a `name` of 1 to 120 characters, `instructions` of 1 to 8,000, and at most 20 steps, each with a `title` of 1 to 200 characters and a `detail` of at most 4,000. A `model` SHALL be one the model catalog holds, or `default`, which is stored as no model. Each mount SHALL be one the workspace catalog holds. Anything else SHALL be refused with 422.

#### Scenario: An unknown model

- **WHEN** a client creates a workflow naming a model the catalog does not hold
- **THEN** the response is 422 and nothing is stored

#### Scenario: Too many steps

- **WHEN** a client creates a workflow with 21 steps
- **THEN** the response is 422

### Requirement: Workflows can be managed over HTTP

The system SHALL list workflows with their triggers and when each last ran at `GET /api/workflows`, return one at `GET /api/workflows/{id}`, create one at `POST /api/workflows`, change the given fields at `PATCH /api/workflows/{id}` and delete one, with its triggers, at `DELETE /api/workflows/{id}`. An unknown id SHALL return 404. Deleting a workflow SHALL keep the conversations it started.

#### Scenario: Changing the instructions

- **WHEN** a client patches a workflow with new `instructions`
- **THEN** the workflow has them and every other field is unchanged

#### Scenario: Deleting a workflow that has run

- **WHEN** a client deletes a workflow that started a run
- **THEN** the workflow and its triggers are gone, and the run's conversation is kept with no `workflow_id`

### Requirement: A built-in workflow is kept

A built-in workflow SHALL NOT be deleted (409), given steps (422) or run by hand (409), because its event starts it as one turn. Its other fields SHALL be editable.

#### Scenario: Deleting a built-in workflow

- **WHEN** a client deletes the `pr-review` workflow
- **THEN** the response is 409 and the workflow is still listed

#### Scenario: Steps on a built-in workflow

- **WHEN** a client patches the `pr-review` workflow with steps
- **THEN** the response is 422

### Requirement: A trigger says when a workflow runs

The system SHALL store triggers, each pointing at one workflow, with a `kind` of `schedule` or `github`, an `enabled` flag and an `owner`. A `schedule` trigger SHALL carry a cron expression or a one-time `run_at`, and a time zone. A workflow MAY have any number of triggers, including none. `PATCH /api/workflows/{id}/triggers/{trigger_id}` SHALL turn a trigger on or off, and return 404 for a trigger of another workflow.

#### Scenario: Two schedules, one workflow

- **WHEN** a workflow has a schedule trigger at 07:00 and another at 18:00
- **THEN** each fires its own run of the same workflow

#### Scenario: A trigger turned off

- **WHEN** a client patches a `github` trigger with `enabled` false
- **THEN** pull request events no longer start that workflow

### Requirement: A workflow can be run by hand

The system SHALL accept `POST /api/workflows/{id}/run`, open the run's thread, queue a job of kind `workflow` for it and return 202 with the `job_id` and the `conversation_id` of the run. It SHALL return 404 for an unknown workflow and 409 for a built-in one.

#### Scenario: Run now

- **WHEN** a client runs a workflow that has no triggers
- **THEN** a job is queued and its conversation has origin `workflow` and that `workflow_id`

### Requirement: A run is a thread set up from its workflow

A run SHALL be a new conversation titled with the workflow's name, with the workflow's mode and model, its mounts loaded and its instructions stored as the first message. The turn SHALL be told that nobody is watching. A mount the workspace catalog no longer holds SHALL be left out, and a model the model catalog no longer holds SHALL fall back to the default. A run SHALL follow the thread rules: it resolves when it ends with nothing open.

#### Scenario: A workflow with a model and a hub

- **WHEN** a run starts for a workflow with model `local` and the hub `notes`
- **THEN** its conversation has model `local`, has `notes` loaded and resolves when the run ends cleanly

#### Scenario: A workflow without steps

- **WHEN** a run starts for a workflow with no steps
- **THEN** it runs one turn on the instructions and has no fixed tasks

### Requirement: Steps run in order, one turn each

When a workflow has steps, a run SHALL add one `fixed` task per step, in order, and the worker SHALL walk them: mark the next open step `in_progress`, run one turn on that step in the run's conversation, and mark it `done` when the turn ends without stopping or waiting. Each step SHALL have the full job timeout.

#### Scenario: Three steps

- **WHEN** a run starts for a workflow with three steps and every turn ends cleanly
- **THEN** three turns run in order, the three tasks are `done` and the conversation is resolved by `run`

### Requirement: A step that cannot finish stops the walk

The walk SHALL stop at a step whose turn fails, is stopped or waits on an approval, leaving that step `in_progress` and the conversation open. When the approvals a step waited on are all answered, the resumed job SHALL finish that step and continue the walk.

#### Scenario: A step that asks

- **WHEN** the second of three steps waits on an approval
- **THEN** the job ends with that step `in_progress` and the third `pending`, and the conversation is open

#### Scenario: The approval is answered

- **WHEN** the person allows the call the second step waited on
- **THEN** the resumed job finishes the second step, runs the third and the conversation resolves

#### Scenario: A step fails

- **WHEN** the turn for a step raises an error
- **THEN** later steps do not run, the conversation stays open and a failure message is left in the inbox

### Requirement: A routine is a schedule trigger and its workflow

The routines API and the agent's routine tools SHALL keep their shapes. A listed routine SHALL be a `schedule` trigger shown with its workflow's `name`, `prompt` (the workflow's instructions), `mode` and `labels`, plus `workflow_id`. Changing a routine's `name`, `prompt`, `mode` or `labels` SHALL change its workflow.

#### Scenario: Existing routines after the migration

- **WHEN** the migration runs on a routine named `Build` with a prompt and a cron expression
- **THEN** `GET /api/routines` lists it with the same id, name, prompt and schedule, and a workflow named `Build` exists

#### Scenario: A routine that sent every reply

- **WHEN** the migration runs on a routine with `notify_always` on
- **THEN** its workflow's instructions end with "When you finish, send me your final reply with leave_message."

#### Scenario: Renaming a routine

- **WHEN** a client patches a routine with a new `name`
- **THEN** its workflow has that name

### Requirement: Creating and deleting a routine keeps workflows tidy

Creating a routine with a name and prompt SHALL create a workflow and a trigger. Creating one with a `workflow_id` SHALL create only the trigger. Deleting a routine SHALL delete its trigger, and its workflow too when the routine created that workflow and it has no other trigger.

#### Scenario: Scheduling an existing workflow

- **WHEN** a client creates a routine with a `workflow_id` and a cron expression
- **THEN** a trigger is added to that workflow and no workflow is created

#### Scenario: Deleting the routine that made a workflow

- **WHEN** a client deletes a routine created with a name and prompt, and its workflow has no other trigger
- **THEN** the trigger and the workflow are both gone

#### Scenario: Deleting one of two schedules

- **WHEN** a client deletes a routine whose workflow has another trigger
- **THEN** the workflow and the other trigger remain

### Requirement: Pull request review is a built-in workflow

The system SHALL hold a workflow with `builtin` set to `pr-review` and a `github` trigger for it. A pull request event the webhook would review SHALL start a review whose first message is that workflow's instructions followed by the event data, and whose conversation records the workflow and the trigger. While the trigger is off, the webhook SHALL answer such an event with 204 and start nothing.

#### Scenario: Edited instructions

- **WHEN** the `pr-review` workflow's instructions are changed and a pull request is opened
- **THEN** the review's first message starts with the new instructions

#### Scenario: Reviews turned off

- **WHEN** the `pr-review` trigger is disabled and a pull request is opened
- **THEN** the response is 204 and no conversation is created

### Requirement: The agent can read and propose workflows

The agent SHALL have `list_workflows`, which is read-only, and `save_workflow`, which creates a workflow with owner `agent`, or replaces every field of an existing workflow that is not built in. `save_workflow` SHALL wait for a person's approval in every mode, SHALL NOT be covered by a saved rule, and SHALL NOT be offered in a run a workflow or an event started, including a review.

#### Scenario: Proposing a workflow

- **WHEN** the agent calls `save_workflow` in `auto` mode
- **THEN** an approval is opened showing the workflow, and nothing is stored until a person allows it

#### Scenario: Inside a run

- **WHEN** a run a workflow started lists its tools
- **THEN** `save_workflow` and `schedule_routine` are not among them

#### Scenario: Over a built-in workflow

- **WHEN** the agent calls `save_workflow` with the id of the `pr-review` workflow
- **THEN** the call is refused and the workflow is unchanged

### Requirement: The agent can schedule a saved workflow

`schedule_routine` SHALL accept a `workflow_id` in place of a name and prompt, and add a schedule trigger to that workflow. Like `save_workflow`, it SHALL NOT be offered in a run a workflow or an event started.

#### Scenario: Scheduling a saved workflow

- **WHEN** the agent calls `schedule_routine` with a `workflow_id` and a cron expression, and a person allows it
- **THEN** the workflow has one more schedule trigger and no workflow is created

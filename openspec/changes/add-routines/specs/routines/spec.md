## ADDED Requirements

### Requirement: A routine is a prompt on a schedule

The system SHALL store routines with a `name` of 1 to 120 characters, a `prompt` of 1 to 8,000 characters, a schedule, a `timezone`, an `owner` of `user` or `agent`, a `mode`, `enabled`, `notify_always` and `labels`. The schedule SHALL be either a five-field `cron` expression or a single `run_at` time, never both. `labels` SHALL be a JSON object that is stored and returned and has no other effect.

#### Scenario: A recurring routine

- **WHEN** a client creates a routine with cron `0 8 * * 1-5` and zone `America/New_York`
- **THEN** it is stored enabled, with its next run at the next 8:00 on a weekday in that zone

#### Scenario: Both schedules or neither

- **WHEN** a client creates a routine with both `cron` and `run_at`, or with neither
- **THEN** the request is rejected and nothing is stored

#### Scenario: A bad expression or zone

- **WHEN** a client creates a routine with a cron expression that does not parse or never fires, or a zone that is not an IANA name
- **THEN** the request is rejected and nothing is stored

#### Scenario: The default zone

- **WHEN** a client creates a routine with no zone
- **THEN** it is stored with the deployment's default zone, which is UTC unless a setting says otherwise

#### Scenario: A one-time routine in the past

- **WHEN** a client creates a routine whose `run_at` has already passed
- **THEN** the request is rejected and nothing is stored

### Requirement: A routine carries a chat mode

A routine SHALL have a `mode` of `manual`, `fast_forward` or `auto`, defaulting to `fast_forward`, and its runs SHALL start in that mode. `plan` and `dangerously_skip` SHALL be rejected. A routine the agent creates SHALL always be `fast_forward`, and the agent SHALL NOT choose a mode.

#### Scenario: A mode for grooming

- **WHEN** a client creates a routine with mode `auto`
- **THEN** its runs start in `auto` mode

#### Scenario: A mode with no one to answer

- **WHEN** a client creates a routine with mode `plan` or `dangerously_skip`
- **THEN** the request is rejected and nothing is stored

#### Scenario: The agent's routine

- **WHEN** the agent schedules a routine
- **THEN** its mode is `fast_forward`, and the tool has no way to name another

### Requirement: Routines can be managed over HTTP

The system SHALL let a client list, create, change and delete routines, and run one at once. Each listed routine SHALL carry its `id`, schedule, `timezone`, `owner`, `mode`, `enabled`, `notify_always`, `next_run_at`, `last_run_at`, `expires_at` and whether it has expired. Changing or deleting a routine that is not stored SHALL return 404.

#### Scenario: Pause and resume

- **WHEN** a client sets `enabled` to false on a routine, and later to true
- **THEN** it first has no next run and does not fire, and then has a next run computed from that moment

#### Scenario: Run now

- **WHEN** a client runs a routine at once
- **THEN** a run starts as for a scheduled fire, and the routine's schedule is unchanged

#### Scenario: Run now while running

- **WHEN** a client runs a routine whose previous run is still in progress
- **THEN** the response is 409 and no run starts

#### Scenario: Unknown routine

- **WHEN** a client changes or deletes an id that is not stored
- **THEN** the response is 404

### Requirement: Scheduled jobs the cluster runs are listed as built-ins

The routine list SHALL also return `builtin` entries for `scrape` (checks data sources) and `dream` (updates the wiki overnight), each with `id`, `name`, `description`, `schedule`, `last_run`, `next_run` and `kind` `builtin`. Their schedules SHALL come from the `SCRAPE_SCHEDULE` and `DREAM_SCHEDULE` settings, and an empty one means unknown. A built-in SHALL NOT be changed, run or deleted through the routine routes.

#### Scenario: Listing

- **WHEN** a client lists routines with `SCRAPE_SCHEDULE` set to `*/5 * * * *`
- **THEN** the `scrape` entry shows that schedule and the next time it matches

#### Scenario: Last run

- **WHEN** a client lists routines
- **THEN** each built-in's `last_run` is the time of the newest Live timeline entry of kind `update` for `scrape` and `dream` for `dream`, or null

#### Scenario: An unknown schedule

- **WHEN** a schedule setting is empty or does not parse
- **THEN** the entry's `next_run` is null

#### Scenario: A write to a built-in

- **WHEN** a client changes, runs or deletes `scrape` or `dream`
- **THEN** the response is 409 and nothing changes

### Requirement: A due routine fires once

When a routine's next run time has passed, the system SHALL start exactly one run for that time, however many workers are running, and SHALL then move the routine to its next run time. For a `run_at` routine the system SHALL then disable it. A run SHALL start within two minutes of its time while a worker is idle between jobs.

#### Scenario: Two workers

- **WHEN** two workers are running and a routine becomes due
- **THEN** one run starts

#### Scenario: A repeated fire

- **WHEN** the same fire for the same routine and time is enqueued twice, such as after a worker restart
- **THEN** one run happens

#### Scenario: A one-time routine

- **WHEN** a `run_at` routine fires
- **THEN** it is disabled and does not fire again

#### Scenario: Daylight saving

- **WHEN** a daily routine at 01:30 in `America/New_York` crosses the autumn change, when that hour happens twice
- **THEN** it fires once that day, and at 01:30 local time on every other day

### Requirement: A missed run fires once

When a routine was due several times while no worker was running, the system SHALL start one run when a worker returns, and SHALL compute the next run time from that moment. When a routine's previous run is still in progress at its next fire time, that fire SHALL be skipped and the routine SHALL move to its following run time.

#### Scenario: Worker down

- **WHEN** an hourly routine was due 5 times while the worker was down
- **THEN** one run starts when the worker returns and the next is an hour later

#### Scenario: A slow run

- **WHEN** a routine is due while its previous run has not finished
- **THEN** no second run starts

#### Scenario: A run waiting for approval

- **WHEN** a routine is due while its previous run waits for an approval in the inbox
- **THEN** no second run starts, and it may again once the approval is answered or expires

### Requirement: Each run is a new conversation

A run SHALL start a new conversation titled with the routine's name, in the routine's mode, containing the routine's prompt as the user's message, answered by the agent as in any chat. The conversation SHALL record the routine that started it and SHALL always be saved and readable. The run SHALL appear on the Live timeline.

#### Scenario: Reading a run

- **WHEN** a routine fires
- **THEN** a new conversation exists with the prompt and the agent's reply, and it names the routine that started it

#### Scenario: Two runs

- **WHEN** a routine fires on two days
- **THEN** there are two separate conversations, and the second does not see the first's messages

#### Scenario: A deleted routine

- **WHEN** a routine is deleted
- **THEN** its earlier conversations stay readable

### Requirement: The agent decides what is worth telling

A run SHALL leave an inbox message only when the agent calls `leave_message` during it, when the run fails, or when `notify_always` is true. A failure message SHALL say that the routine failed and why. With `notify_always`, a finished run's final reply SHALL also be left as a message titled with the routine's name.

#### Scenario: The agent speaks up

- **WHEN** a run calls `leave_message`
- **THEN** that message is in the inbox, and the run's reply alone is not

#### Scenario: A quiet run

- **WHEN** a run finishes without calling `leave_message` and `notify_always` is false
- **THEN** no inbox message is left, and the conversation is still there

#### Scenario: A failed run

- **WHEN** a run fails
- **THEN** an inbox message says the routine failed and gives the reason, whatever `notify_always` is

#### Scenario: Notify always

- **WHEN** a run with `notify_always` true finishes
- **THEN** an inbox message holds its final reply

### Requirement: A fire is not an approval

A run SHALL follow the same tool policy and mode as a chat. A call that needs approval SHALL wait in the inbox for an answer like any other approval, and the run SHALL continue after the answer. A fire SHALL NOT approve or pre-approve any call.

#### Scenario: An unattended ask

- **WHEN** a run calls a tool that needs approval and nobody is watching
- **THEN** an approval item waits in the inbox, the tool does not run, and the run continues once it is answered

### Requirement: The agent can manage routines

The agent SHALL have `schedule_routine`, `list_routines` and `cancel_routine` tools. `schedule_routine` SHALL take a name, a prompt, a cron expression or a time, and optionally a zone and `notify_always`, and SHALL create a routine with owner `agent`. `list_routines` SHALL return routines a page at a time with a `total` and a `next_cursor`. `cancel_routine` SHALL disable a routine by id.

#### Scenario: Scheduling

- **WHEN** the agent calls `schedule_routine` and the person approves
- **THEN** a routine exists with owner `agent`

#### Scenario: Cancelling

- **WHEN** the agent cancels a routine
- **THEN** it is listed as not enabled and does not fire

### Requirement: The agent's schedule waits for approval, every time

A `schedule_routine` call SHALL wait for a person's approval that shows the full prompt, the schedule, the zone and the conversation that proposed it. It SHALL wait by default and SHALL be on the list of calls that always wait in `auto` mode. A saved "allow always" rule SHALL NOT cover it. If the person denies it, no routine SHALL be stored.

#### Scenario: Approval shows the prompt

- **WHEN** the agent proposes a routine
- **THEN** the approval item shows the prompt text and schedule exactly as they would run

#### Scenario: Denied

- **WHEN** the person denies the approval
- **THEN** no routine is stored and the agent is told it was denied

#### Scenario: A saved rule

- **WHEN** the person has previously chosen "allow always" for a `schedule_routine` call
- **THEN** the next `schedule_routine` call still waits for approval

#### Scenario: Auto mode

- **WHEN** a conversation in `auto` mode calls `schedule_routine`
- **THEN** it waits for approval without asking the classifier

### Requirement: A run started by a routine cannot create routines

The agent SHALL NOT be offered `schedule_routine` during a run that a routine started, including after the run resumes from an approval. It MAY still list and cancel routines.

#### Scenario: A routine tries to spawn another

- **WHEN** a routine's run asks for the tools it can use
- **THEN** `schedule_routine` is not among them, and `list_routines` and `cancel_routine` are

### Requirement: Agent-created routines are limited

A routine the agent creates SHALL NOT recur more often than the floor, 15 minutes by default, and at most the cap of enabled agent routines, 20 by default, SHALL exist. A recurring one SHALL carry an `expires_at` 7 days after creation, SHALL stop firing then, and SHALL stay listed as expired until a person renews or deletes it. One-time routines and routines with owner `user` SHALL NOT expire. A person SHALL be able to set a routine as often as every 5 minutes.

#### Scenario: Too often

- **WHEN** the agent proposes a routine that recurs every 5 minutes
- **THEN** the call is rejected and names the 15-minute floor

#### Scenario: Too many

- **WHEN** 20 enabled agent routines exist and the agent proposes another
- **THEN** the call is rejected and names the cap

#### Scenario: Expiry

- **WHEN** an agent-created recurring routine is 7 days old
- **THEN** it stops firing and is listed as expired

#### Scenario: Renewal

- **WHEN** a person renews an expired routine
- **THEN** it fires again, with a new `expires_at` 7 days out

### Requirement: The web UI lists routines

The web UI SHALL have a Routines view that lists every routine and the built-ins with their name, schedule, owner, next run, last run and expiry, and lets a person pause, resume, run now, renew and delete a routine.

#### Scenario: Seeing what the agent set up

- **WHEN** the agent has created a routine
- **THEN** the Routines view lists it with owner `agent` and its expiry

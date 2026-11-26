## MODIFIED Requirements

### Requirement: Every job is recorded on a live timeline

Before handling a job, the worker SHALL record it with its job id, its kind (`chat`, `update`, `review`, `resume` or `dream`) and its data: the conversation id when the job has one, and the job's own data, such as an update job's item. Once the job is routed, the entry SHALL also carry the decision's `action`, `routed_by`, `confidence` and `reason`. The system SHALL list the newest 100 entries, newest first, at `/api/live`, each with its `id`, `kind`, `data`, creation time, and those four decision fields, which are null for an entry with no decision.

#### Scenario: A chat job appears

- **WHEN** the worker picks up a chat job
- **THEN** `/api/live` lists an entry of kind `chat` with that conversation's id, action `chat` and routed by `rules`

#### Scenario: A resume job appears

- **WHEN** the worker picks up a resume job
- **THEN** `/api/live` lists an entry of kind `resume` with the conversation id and the answered item ids

#### Scenario: An entry from before routing

- **WHEN** an entry was recorded before routing existed
- **THEN** `/api/live` lists it with null decision fields

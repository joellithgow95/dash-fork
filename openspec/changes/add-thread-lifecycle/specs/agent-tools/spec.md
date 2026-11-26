## ADDED Requirements

### Requirement: Thread tools never wait for approval

The `add_tasks`, `update_task` and `resolve_thread` tools SHALL be offered in every chat mode, including `plan`, and a call to one SHALL run without an approval in every mode, including `manual`. A tool the policy sets to `never` SHALL still be hidden.

#### Scenario: Manual mode

- **WHEN** a conversation is in `manual` mode and the agent calls `add_tasks`
- **THEN** the tasks are added and no approval is opened

#### Scenario: Plan mode

- **WHEN** a conversation is in `plan` mode
- **THEN** the agent is offered `add_tasks` and `update_task`

## ADDED Requirements

### Requirement: A conversation records the workflow that started it

The system SHALL store on a conversation the `workflow_id` of the workflow that started it, if any, and return it wherever it returns a conversation. A conversation started by running a workflow by hand SHALL have the origin `workflow`. Deleting the workflow SHALL keep the conversation and clear its `workflow_id`.

#### Scenario: A run by hand

- **WHEN** a workflow is run by hand
- **THEN** the run's conversation has origin `workflow`, that `workflow_id` and no `routine_id`

#### Scenario: Filtering by the new origin

- **WHEN** a client lists conversations with `origin=workflow`
- **THEN** only conversations started by running a workflow by hand are returned

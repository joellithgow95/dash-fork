## ADDED Requirements

### Requirement: Conversations are returned with their thread fields

The system SHALL return, wherever it returns a conversation, its `status`, `state`, `tasks`, `resolved_at`, `resolved_by` and `resolved_note`, and its `job_id` while it is `working`, next to every existing field. The conversation list SHALL accept a `status` of `open` or `resolved` and return only conversations with that status. With no `status` the list SHALL be unchanged.

#### Scenario: Open threads only

- **WHEN** a client lists conversations with `status=open`
- **THEN** no resolved conversation is returned

#### Scenario: An unknown status

- **WHEN** a client lists conversations with `status=archived`
- **THEN** the response is 422

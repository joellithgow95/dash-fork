## ADDED Requirements

### Requirement: A conversation records where it came from

The system SHALL store an `origin` on every conversation, one of `chat`, `dream`, `review` or `routine`, set when it is created. It SHALL return `origin` wherever it returns a conversation.

#### Scenario: A conversation made in the web UI

- **WHEN** a client creates a conversation
- **THEN** the response includes `origin` with the value `chat`

#### Scenario: Conversations the system starts

- **WHEN** the dream, a GitHub review or a routine run creates a conversation
- **THEN** its origin is `dream`, `review` or `routine` respectively, and a routine run also records its `routine_id`

#### Scenario: Existing conversations

- **WHEN** the migration runs on existing conversations
- **THEN** those with a `routine_id`, a dream title or a review title are labelled `routine`, `dream` or `review`, and the rest `chat`

### Requirement: The conversation list can be filtered and sized

The system SHALL accept on the conversation list a repeatable `origin`, a `q` and a `limit`. `origin` SHALL be one of the four origins. `q` SHALL match titles as a case-insensitive substring. `limit` SHALL default to 50 and be at most 200. With none of them the list SHALL be unchanged.

#### Scenario: Filter by origin

- **WHEN** a client lists conversations with `origin=dream&origin=review`
- **THEN** only dream and review conversations are returned, most recently active first

#### Scenario: An unknown origin

- **WHEN** a client lists conversations with `origin=system`
- **THEN** the response is 422

#### Scenario: Search by title

- **WHEN** a client lists conversations with `q=plan`
- **THEN** conversations whose title contains `plan` in any case are returned

#### Scenario: Wildcards in the search are literal

- **WHEN** a client lists conversations with `q=%`
- **THEN** only titles containing a percent sign are returned

#### Scenario: The limit is capped

- **WHEN** a client lists conversations with `limit=201` or `limit=0`
- **THEN** the response is 422

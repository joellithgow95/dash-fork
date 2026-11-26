## ADDED Requirements

### Requirement: Sources named in config are listed as built in

`GET /api/sources` SHALL also list each source named in `SCRAPE_SOURCES`, with `origin` `config`, its `kind` and `target`, and the time it last produced an item or null. A stored source SHALL have `origin` `stored`. A configured source that has the same kind and target as a stored one SHALL be listed once, as stored.

#### Scenario: A feed set in the chart

- **WHEN** `SCRAPE_SOURCES` names an Atom feed and no stored source has it
- **THEN** it is listed with `origin` `config` and `enabled` true

#### Scenario: The same source in both places

- **WHEN** a stored source has the same kind and target as one in `SCRAPE_SOURCES`
- **THEN** it is listed once, as stored

### Requirement: A configured source cannot be changed through the API

The system SHALL refuse to change or delete a configured source with 409, and the response SHALL say that it is set in config.

#### Scenario: Pause a built-in source

- **WHEN** a client patches a configured source to disabled
- **THEN** the response is 409 and nothing changes

### Requirement: The chart can follow the upstream releases feed

The chart SHALL add the upstream releases feed to the sources `dash scrape` checks when `upstream.feed.enabled` is true, using `upstream.feed.url`, and SHALL NOT add it when false.

#### Scenario: Turned off

- **WHEN** `upstream.feed.enabled` is false
- **THEN** `SCRAPE_SOURCES` does not contain the upstream feed

#### Scenario: A fork

- **WHEN** `upstream.feed.url` is set to the fork's own releases feed
- **THEN** `SCRAPE_SOURCES` contains that feed in place of the upstream one

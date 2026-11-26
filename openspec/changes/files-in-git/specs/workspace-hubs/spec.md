## ADDED Requirements

### Requirement: The wiki and artifacts hubs are built in

The system SHALL keep two hubs that are not in the catalog, `wiki` and `artifacts`, as bare repositories at `/config/hubs/wiki.git` and `/config/hubs/artifacts.git`. The worker SHALL create them at start when they are missing: `artifacts` with one commit on `main` holding an `AGENTS.md` that says what the hub is for, and `wiki` as the wiki capability says. Both SHALL refuse pushes that are not fast-forward and deletions of `main`. A catalog hub named `wiki` or `artifacts` SHALL stop the worker at start with an error. `mount_hub` SHALL refuse both built-in names: the system mounts them itself.

#### Scenario: First start

- **WHEN** the worker starts and neither built-in hub exists
- **THEN** both exist, and they are created only once when several workers start together

#### Scenario: A force push

- **WHEN** a command in the sandbox runs `git push --force` to the `artifacts` hub's `main`
- **THEN** the push is refused and artifact version numbers are unchanged

#### Scenario: A clashing catalog

- **WHEN** the catalog names a hub `wiki`
- **THEN** the worker does not start and says the name is reserved

## MODIFIED Requirements

### Requirement: Hubs are git repositories in the sandbox

The system SHALL keep each hub, built in or from the catalog, as a bare git repository at `/config/hubs/<name>.git` in the sandbox. A catalog hub SHALL be created the first time any conversation loads it, with one commit on `main` holding an `AGENTS.md` of the hub's name and summary. Commands that start together on the first use SHALL create it once. Every hub SHALL be readable through the files API, and nothing in dash SHALL rewrite a hub's `main`.

#### Scenario: First use

- **WHEN** a conversation loads a hub that has never been used
- **THEN** `hubs/<name>/AGENTS.md` holds the name and summary and `git log` shows one commit

#### Scenario: Twelve commands at once

- **WHEN** twelve first commands of one conversation start together with a hub loaded
- **THEN** the hub exists once and `hubs/<name>` holds no nested copy

#### Scenario: Browsing a hub

- **WHEN** a conversation publishes `plan.md` to the hub `toolhead`
- **THEN** `GET /api/files/toolhead/raw?path=plan.md` returns it
